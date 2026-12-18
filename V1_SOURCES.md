# What came from v1

v1: github.com/cihantanaydin-svg/WenArt_RUN, branch `Fable_2nd`, commit `a4697dd` (2026-12-18).

| v2 path | v1 path | what it does in v2 | what changed |
|---|---|---|---|
| `scripts/cloud-setup.sh` | `scripts/cloud-setup.sh`, `scripts/pod_setup.sh` (Blender pin) | builds LibreDWG 0.14 (pinned commit, the INSERT-attribute patch) and fetches Blender 5.2.2 (sha256 checked) in the cloud session | new home `~/.cache/wenart2`; v1's PDF and OCR packages dropped; Blender added so guide passes render here on the CPU |
