# What came from v1

v1: github.com/cihantanaydin-svg/WenArt_RUN, branch `Fable_2nd`, commit `a4697dd` (2026-12-18).

| v2 path | v1 path | what it does in v2 | what changed |
|---|---|---|---|
| `scripts/cloud-setup.sh` | `scripts/cloud-setup.sh`, `scripts/pod_setup.sh` (Blender pin) | builds LibreDWG 0.14 (pinned commit, the INSERT-attribute patch) and fetches Blender 5.2.2 (sha256 checked) in the cloud session | new home `~/.cache/wenart2`; v1's PDF and OCR packages dropped; Blender added so guide passes render here on the CPU |
| `wenart2/render/cameras.py` (lens, eye height) | `wenart/blender/cameras.py` (`CAMERA_HEIGHT`, the 18 mm wide lens of Milestone 8 on a 36 mm sensor) | interior camera basics: wide lens, eye height | only the two numbers; eye height 1.5 m (v1 1.4 m); none of v1's camera search, scoring or furniture checks. Test: `tests/test_cameras.py` |
| `wenart2/render/guide_bpy.py` (render settings) | `wenart/blender/render.py` (Cycles CPU, OIDN denoise, passes read back from EXR with Blender's bundled OpenImageIO, no compositor) | how to get Z, Normal and Object Index out of Blender 5.2.2 in the background | idea only, no code copied; Blender 5.2.2 writes multilayer EXR as one subimage per pass (found here); own tone map instead of v1's AgX look and per-camera metering. Test: `tests/test_guide.py` (blender marker) |
| `wenart2/render/guide_bpy.py` (light rig) | `wenart/blender/lighting.py` (sun lamp plus sky world, soft sun) | one sun lamp and a sky colour world | no portals, no room rig, no mood table; sun 3.5 W/m2 in Blender units (v1 used 1000 W/m2 with a matching exposure). Test: `tests/test_guide.py` |
