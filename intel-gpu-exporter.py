from prometheus_client import start_http_server, Gauge
from pathlib import Path
import os
import subprocess
import json
import logging

import time

igpu_engines_blitter_0_busy = Gauge(
    "igpu_engines_blitter_0_busy", "Blitter 0 busy utilisation %"
)
igpu_engines_blitter_0_sema = Gauge(
    "igpu_engines_blitter_0_sema", "Blitter 0 sema utilisation %"
)
igpu_engines_blitter_0_wait = Gauge(
    "igpu_engines_blitter_0_wait", "Blitter 0 wait utilisation %"
)

igpu_engines_render_3d_0_busy = Gauge(
    "igpu_engines_render_3d_0_busy", "Render 3D 0 busy utilisation %"
)
igpu_engines_render_3d_0_sema = Gauge(
    "igpu_engines_render_3d_0_sema", "Render 3D 0 sema utilisation %"
)
igpu_engines_render_3d_0_wait = Gauge(
    "igpu_engines_render_3d_0_wait", "Render 3D 0 wait utilisation %"
)

igpu_engines_video_0_busy = Gauge(
    "igpu_engines_video_0_busy", "Video 0 busy utilisation %"
)
igpu_engines_video_0_sema = Gauge(
    "igpu_engines_video_0_sema", "Video 0 sema utilisation %"
)
igpu_engines_video_0_wait = Gauge(
    "igpu_engines_video_0_wait", "Video 0 wait utilisation %"
)

igpu_engines_video_enhance_0_busy = Gauge(
    "igpu_engines_video_enhance_0_busy", "Video Enhance 0 busy utilisation %"
)
igpu_engines_video_enhance_0_sema = Gauge(
    "igpu_engines_video_enhance_0_sema", "Video Enhance 0 sema utilisation %"
)
igpu_engines_video_enhance_0_wait = Gauge(
    "igpu_engines_video_enhance_0_wait", "Video Enhance 0 wait utilisation %"
)

igpu_frequency_actual = Gauge("igpu_frequency_actual", "Frequency actual MHz")
igpu_frequency_requested = Gauge("igpu_frequency_requested", "Frequency requested MHz")

igpu_imc_bandwidth_reads = Gauge("igpu_imc_bandwidth_reads", "IMC reads MiB/s")
igpu_imc_bandwidth_writes = Gauge("igpu_imc_bandwidth_writes", "IMC writes MiB/s")

igpu_interrupts = Gauge("igpu_interrupts", "Interrupts/s")

igpu_period = Gauge("igpu_period", "Period ms")

igpu_power_gpu = Gauge("igpu_power_gpu", "GPU power W")
igpu_power_package = Gauge("igpu_power_package", "Package power W")

igpu_rc6 = Gauge("igpu_rc6", "RC6 %")

MAX_BUFFER_SIZE = 1_048_576  # 1 MiB


def drm_clients(proc_root, workloads):
    clients = {}
    ambiguous = set()
    for pid in proc_root.iterdir():
        if not pid.name.isdecimal():
            continue
        try:
            cgroups = (pid / "cgroup").read_text().splitlines()
            components = {
                part
                for line in cgroups
                for part in line.split(":", 2)[-1].split("/")
            }
            names = workloads.keys() & components
            if len(names) != 1:
                continue
            workload = workloads[names.pop()]
            files = tuple((pid / "fdinfo").iterdir())
        except OSError:
            continue

        for fd in files:
            try:
                lines = fd.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            fields = {}
            for line in lines:
                key, _, value = line.partition(":")
                fields[key] = value.strip()
            if fields.get("drm-driver") not in ("i915", "xe"):
                continue
            device = fields.get("drm-pdev")
            client = fields.get("drm-client-id")
            if not device or not client:
                continue
            for key, value in fields.items():
                if not key.startswith("drm-engine-") or not value.endswith(" ns"):
                    continue
                duration = value[:-3]
                if not duration.isdecimal():
                    continue
                engine = key.removeprefix("drm-engine-")
                identity = (device, client, engine)
                previous_workload, previous_time = clients.get(identity, (workload, 0))
                # Processes can share a DRM file descriptor.
                if previous_workload != workload:
                    ambiguous.add(identity)
                clients[identity] = (workload, max(previous_time, int(duration)))
    for identity in ambiguous:
        del clients[identity]
    return clients


def workloads_from_json(raw):
    config = json.loads(raw)
    if not isinstance(config, dict):
        raise ValueError("expected a JSON object mapping workload names to cgroups")
    workloads = {}
    for name, cgroup in config.items():
        if (
            not name.strip()
            or not isinstance(cgroup, str)
            or not cgroup
            or cgroup != cgroup.strip()
            or "/" in cgroup
            or cgroup in workloads
        ):
            raise ValueError("each workload needs a non-empty name and a distinct cgroup path component")
        workloads[cgroup] = name
    return workloads


class WorkloadUsage:
    def __init__(self, workloads, config_path=None, proc_root=Path("/proc")):
        self.config_path = config_path
        self.workloads = workloads
        self.config_error = None
        self.proc_root = proc_root
        self.metric = Gauge(
            "igpu_workload_engine_busy_percent",
            "DRM engine time per workload as a percentage of one engine",
            ["workload", "device", "engine"],
        )
        self.labels = set()
        self.previous = {}
        self.sample_time = None

    def reload_config(self):
        try:
            workloads = workloads_from_json(self.config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            if str(error) != self.config_error:
                logging.warning(
                    "Could not load %s, keeping the previous workload configuration: %s",
                    self.config_path,
                    error,
                )
                self.config_error = str(error)
        else:
            self.workloads = workloads
            self.config_error = None

    def sample(self):
        if self.config_path is not None:
            self.reload_config()
        sample_time = time.monotonic_ns()
        clients = drm_clients(self.proc_root, self.workloads) if self.workloads else {}
        if self.sample_time is not None:
            elapsed = sample_time - self.sample_time
            totals = {}
            for identity, (workload, duration) in clients.items():
                previous = self.previous.get(identity)
                if (
                    previous is None
                    or previous[0] != workload
                    or duration < previous[1]
                ):
                    continue
                device, _, engine = identity
                labels = (workload, device, engine)
                totals[labels] = totals.get(labels, 0) + duration - previous[1]
            for labels, duration in totals.items():
                self.metric.labels(*labels).set(100 * duration / elapsed)
            for labels in self.labels - totals.keys():
                self.metric.remove(*labels)
            self.labels = set(totals)
        self.previous = clients
        self.sample_time = sample_time

    def reset(self):
        self.metric.clear()
        self.labels.clear()
        self.previous = {}
        self.sample_time = None


def _engine(data, name):
    engines = data.get("engines", {})
    return engines.get(name + "/0") or engines.get(name) or {}


def update(data):
    blitter = _engine(data, "Blitter")
    igpu_engines_blitter_0_busy.set(blitter.get("busy", 0.0))
    igpu_engines_blitter_0_sema.set(blitter.get("sema", 0.0))
    igpu_engines_blitter_0_wait.set(blitter.get("wait", 0.0))

    render = _engine(data, "Render/3D")
    igpu_engines_render_3d_0_busy.set(render.get("busy", 0.0))
    igpu_engines_render_3d_0_sema.set(render.get("sema", 0.0))
    igpu_engines_render_3d_0_wait.set(render.get("wait", 0.0))

    video = _engine(data, "Video")
    igpu_engines_video_0_busy.set(video.get("busy", 0.0))
    igpu_engines_video_0_sema.set(video.get("sema", 0.0))
    igpu_engines_video_0_wait.set(video.get("wait", 0.0))

    venh = _engine(data, "VideoEnhance")
    igpu_engines_video_enhance_0_busy.set(venh.get("busy", 0.0))
    igpu_engines_video_enhance_0_sema.set(venh.get("sema", 0.0))
    igpu_engines_video_enhance_0_wait.set(venh.get("wait", 0.0))

    igpu_frequency_actual.set(data.get("frequency", {}).get("actual", 0))
    igpu_frequency_requested.set(data.get("frequency", {}).get("requested", 0))

    igpu_imc_bandwidth_reads.set(data.get("imc-bandwidth", {}).get("reads", 0))
    igpu_imc_bandwidth_writes.set(data.get("imc-bandwidth", {}).get("writes", 0))

    igpu_interrupts.set(data.get("interrupts", {}).get("count", 0))

    igpu_period.set(data.get("period", {}).get("duration", 0))

    igpu_power_gpu.set(data.get("power", {}).get("GPU", 0))
    igpu_power_package.set(data.get("power", {}).get("Package", 0))

    igpu_rc6.set(data.get("rc6", {}).get("value", 0))


if __name__ == "__main__":
    debug = logging.DEBUG if os.getenv("DEBUG", "") in ("true", "1", "yes") else logging.INFO
    logging.basicConfig(format="%(asctime)s - %(message)s", level=debug)

    try:
        period = int(os.getenv("REFRESH_PERIOD_MS", "10000"))
    except (ValueError, TypeError):
        period = 10000

    if period <= 0:
        period = 10000

    device = os.getenv("DEVICE")

    workload_env = os.getenv("WORKLOADS")
    workload_config = os.getenv("WORKLOAD_CONFIG")
    usage = None
    if workload_env:
        try:
            workloads = workloads_from_json(workload_env)
        except ValueError as error:
            raise SystemExit(f"Invalid WORKLOADS: {error}") from None
        if workloads:
            usage = WorkloadUsage(workloads)
    elif workload_config:
        usage = WorkloadUsage({}, config_path=Path(workload_config))
    else:
        workloads = {}
        for name in ("frigate", "jellyfin"):
            cgroup = os.getenv(f"{name.upper()}_CGROUP", "").strip()
            if not cgroup:
                continue
            if "/" in cgroup or cgroup in workloads:
                raise SystemExit(f"Use a distinct cgroup name for {name.upper()}_CGROUP")
            workloads[cgroup] = name
        if workloads:
            usage = WorkloadUsage(workloads)

    start_http_server(9922)

    cmd = ["intel_gpu_top", "-J", "-s", str(period)]
    if device is not None:
        cmd += ["-d", device]

    retry_delay = 10

    while True:
        process = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )

        logging.info("Started intel_gpu_top with period=%s", period)
        output = ""
        depth = 0

        try:
            for line in process.stdout:
                line = line.decode("utf-8").strip()

                if not line or line in ("[", "]", ","):
                    continue

                output += line
                depth += line.count("{") - line.count("}")

                if len(output) > MAX_BUFFER_SIZE:
                    logging.warning("Output buffer exceeded max size, resetting")
                    output = ""
                    depth = 0

                if depth == 0 and output:
                    try:
                        data = json.loads(output.strip(","))
                        logging.debug(data)
                        update(data)
                        if usage is not None:
                            try:
                                usage.sample()
                            except OSError:
                                logging.exception("Could not read DRM workload usage")
                                usage.reset()
                        output = ""
                    except json.JSONDecodeError:
                        continue
        finally:
            if usage is not None:
                usage.reset()
            if process.poll() is None:
                process.kill()
                process.wait()

        stderr_output = process.stderr.read().decode("utf-8", errors="replace").strip()
        if process.returncode != 0:
            logging.error("intel_gpu_top exited with code %s: %s", process.returncode, stderr_output or "(no stderr)")
        elif stderr_output:
            logging.warning("intel_gpu_top stderr: %s", stderr_output)

        logging.info("Restarting intel_gpu_top in %ss", retry_delay)
        time.sleep(retry_delay)
