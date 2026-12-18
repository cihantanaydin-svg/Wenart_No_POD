# What came from v1

v1: github.com/cihantanaydin-svg/WenArt_RUN, branch `Fable_2nd`, commit `a4697dd` (2026-12-18).

| v2 path | v1 path | what it does in v2 | what changed |
|---|---|---|---|
| `scripts/cloud-setup.sh` | `scripts/cloud-setup.sh`, `scripts/pod_setup.sh` (Blender pin) | builds LibreDWG 0.14 (pinned commit, the INSERT-attribute patch) and fetches Blender 5.2.2 (sha256 checked) in the cloud session | new home `~/.cache/wenart2`; v1's PDF and OCR packages dropped; Blender added so guide passes render here on the CPU |
| `scripts/pod.py` | `scripts/gpu_run.py` (`api()` with its User-Agent and retries, `pod_create_body`, `catalog()`/`dc_availability()`/`find_volume()`, `our_pods`, terminate) | the pod runner: gpus, up, deploy, log, status, down | prefix `wenart2-`; one GPU, 80 GB disk, cheapest NVIDIA card in stock instead of v1's priority list; per-pod budget (`--max-usd`, at most $10) instead of the daily caps; no job collection (the orchestrator calls the pod over HTTPS); COSTS.md row on `down` |
| `scripts/pod_boot.sh` | `scripts/pod_entry.sh` (`stop_pod`, the watchdog) | arms the max-minutes watchdog and a 20-minute idle watchdog first, then runs `pod_recv.py` | v1's job, repo clone, status files and result packing dropped |
