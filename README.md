# intel-gpu-exporter

Prometheus exporter for Intel GPU metrics using `intel_gpu_top`.

## Deployment

### Docker Compose

```yaml
services:
  intel-gpu-exporter:
    image: ghcr.io/slother/intel-gpu-exporter:rolling
    container_name: intel-gpu-exporter
    restart: unless-stopped
    privileged: true
    ports:
      - 9922:9922
    devices:
      - /dev/dri:/dev/dri
    environment:
      REFRESH_PERIOD_MS: "5000"
```

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `REFRESH_PERIOD_MS` | `10000` | Polling interval in ms for `intel_gpu_top` |
| `DEVICE` | (all) | Specific GPU device to monitor |
| `DEBUG` | `false` | Set to `true`, `1`, or `yes` for debug logging |
| `WORKLOADS` | (unset) | JSON object mapping workload names to exact cgroup path components |
| `WORKLOAD_CONFIG` | (unset) | Path to a JSON file with the same mapping, used when `WORKLOADS` is empty or unset |
| `FRIGATE_CGROUP` | (unset) | Frigate cgroup path component when both mapping variables are empty or unset |
| `JELLYFIN_CGROUP` | (unset) | Jellyfin cgroup path component when both mapping variables are empty or unset |

### Configuration Examples

- [Prometheus scrape config](examples/prometheus.md)
- [Grafana Alloy config](examples/alloy.river)
- [Grafana dashboard](examples/simple-grafana-dash.json)

### GPU usage by workload

The host panels include all activity on the GPU observed by `intel_gpu_top`.
The optional workload panel uses Linux DRM client counters and groups the
processes in each configured cgroup, including their FFmpeg children.

On Docker with the `systemd` cgroup driver, add these settings to the
respective Compose services and recreate those containers:

```yaml
services:
  frigate:
    cgroup_parent: frigate.slice
  jellyfin:
    cgroup_parent: jellyfin.slice
  intel-gpu-exporter:
    pid: host
    cgroup: host
    environment:
      WORKLOADS: "${WORKLOADS:-}"
```

Set the mapping in the `.env` file beside the Compose file:

```dotenv
WORKLOADS='{"frigate":"frigate.slice","jellyfin":"jellyfin.slice"}'
```

Give new services a dedicated cgroup and add their mappings, for example
`"plex":"plex.slice"`. To apply an environment change, recreate the exporter
with `docker compose up -d --force-recreate intel-gpu-exporter`. The app and
its cgroup must already be running for its GPU usage to appear.

Keep the exporter's existing privileged and device settings. Host PID and
cgroup access allow it to read the applications' `/proc/<pid>/fdinfo` and
`/proc/<pid>/cgroup` entries. On `cgroupfs`, use dedicated parents such as
`/frigate` and `/jellyfin` and use `frigate` and `jellyfin` as the JSON values.

### Reload mappings from a file

For changes while the exporter is running, replace the `WORKLOADS` entry in
the exporter's Compose environment with `WORKLOAD_CONFIG: /config/workloads.json`
and add the read-only volume `./intel-gpu-config:/config:ro`. Create
`intel-gpu-config/workloads.json` beside the Compose file:

```json
{
  "frigate": "frigate.slice",
  "jellyfin": "jellyfin.slice"
}
```

The exporter rereads the file with each GPU sample. Editing it takes effect
without restarting the exporter. Use `{}` in either mapping to
disable workload metrics. An unreadable or invalid file leaves the last valid
configuration active. Mount the directory so atomic file replacements on the
host remain visible inside the container.

`igpu_workload_engine_busy_percent{workload,device,engine}` reports sampled
engine time. The `device` label is the PCI address and this metric covers
Intel devices exposing nanosecond engine counters, independently of `DEVICE`.
100% represents the capacity of one engine and parallel use of multiple
engines of the same class can exceed 100%. A series needs two consecutive
readings of a DRM client. Short-lived clients, software transcoding and
Jellyfin Direct Play may produce no series.

## Metrics

```bash
# HELP igpu_engines_blitter_0_busy Blitter 0 busy utilisation %
# TYPE igpu_engines_blitter_0_busy gauge
igpu_engines_blitter_0_busy 0.0
# HELP igpu_engines_blitter_0_sema Blitter 0 sema utilisation %
# TYPE igpu_engines_blitter_0_sema gauge
igpu_engines_blitter_0_sema 0.0
# HELP igpu_engines_blitter_0_wait Blitter 0 wait utilisation %
# TYPE igpu_engines_blitter_0_wait gauge
igpu_engines_blitter_0_wait 0.0
# HELP igpu_engines_render_3d_0_busy Render 3D 0 busy utilisation %
# TYPE igpu_engines_render_3d_0_busy gauge
igpu_engines_render_3d_0_busy 0.0
# HELP igpu_engines_render_3d_0_sema Render 3D 0 sema utilisation %
# TYPE igpu_engines_render_3d_0_sema gauge
igpu_engines_render_3d_0_sema 0.0
# HELP igpu_engines_render_3d_0_wait Render 3D 0 wait utilisation %
# TYPE igpu_engines_render_3d_0_wait gauge
igpu_engines_render_3d_0_wait 0.0
# HELP igpu_engines_video_0_busy Video 0 busy utilisation %
# TYPE igpu_engines_video_0_busy gauge
igpu_engines_video_0_busy 0.0
# HELP igpu_engines_video_0_sema Video 0 sema utilisation %
# TYPE igpu_engines_video_0_sema gauge
igpu_engines_video_0_sema 0.0
# HELP igpu_engines_video_0_wait Video 0 wait utilisation %
# TYPE igpu_engines_video_0_wait gauge
igpu_engines_video_0_wait 0.0
# HELP igpu_engines_video_enhance_0_busy Video Enhance 0 busy utilisation %
# TYPE igpu_engines_video_enhance_0_busy gauge
igpu_engines_video_enhance_0_busy 0.0
# HELP igpu_engines_video_enhance_0_sema Video Enhance 0 sema utilisation %
# TYPE igpu_engines_video_enhance_0_sema gauge
igpu_engines_video_enhance_0_sema 0.0
# HELP igpu_engines_video_enhance_0_wait Video Enhance 0 wait utilisation %
# TYPE igpu_engines_video_enhance_0_wait gauge
igpu_engines_video_enhance_0_wait 0.0
# HELP igpu_frequency_actual Frequency actual MHz
# TYPE igpu_frequency_actual gauge
igpu_frequency_actual 0.0
# HELP igpu_frequency_requested Frequency requested MHz
# TYPE igpu_frequency_requested gauge
igpu_frequency_requested 0.0
# HELP igpu_imc_bandwidth_reads IMC reads MiB/s
# TYPE igpu_imc_bandwidth_reads gauge
igpu_imc_bandwidth_reads 733.353818
# HELP igpu_imc_bandwidth_writes IMC writes MiB/s
# TYPE igpu_imc_bandwidth_writes gauge
igpu_imc_bandwidth_writes 166.044782
# HELP igpu_interrupts Interrupts/s
# TYPE igpu_interrupts gauge
igpu_interrupts 0.0
# HELP igpu_period Period ms
# TYPE igpu_period gauge
igpu_period 5000.241296
# HELP igpu_power_gpu GPU power W
# TYPE igpu_power_gpu gauge
igpu_power_gpu 0.0
# HELP igpu_power_package Package power W
# TYPE igpu_power_package gauge
igpu_power_package 5.480595
# HELP igpu_rc6 RC6 %
# TYPE igpu_rc6 gauge
igpu_rc6 99.999993
```
