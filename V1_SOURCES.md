# What came from v1

v1: github.com/cihantanaydin-svg/WenArt_RUN, branch `Fable_2nd`, commit `a4697dd` (2026-12-18).

| v2 path | v1 path | what it does in v2 | what changed |
|---|---|---|---|
| `scripts/cloud-setup.sh` | `scripts/cloud-setup.sh`, `scripts/pod_setup.sh` (Blender pin) | builds LibreDWG 0.14 (pinned commit, the INSERT-attribute patch) and fetches Blender 5.2.2 (sha256 checked) in the cloud session | new home `~/.cache/wenart2`; v1's PDF and OCR packages dropped; Blender added so guide passes render here on the CPU |
| `scripts/pod.py` | `scripts/gpu_run.py` (`api()` with its User-Agent and retries, `pod_create_body`, `catalog()`/`dc_availability()`/`find_volume()`, `our_pods`, terminate) | the pod runner: gpus, up, deploy, log, status, down | prefix `wenart2-`; one GPU, 80 GB disk, cheapest NVIDIA card in stock instead of v1's priority list; per-pod budget (`--max-usd`, at most $10) instead of the daily caps; no job collection (the orchestrator calls the pod over HTTPS); COSTS.md row on `down` |
| `scripts/pod_boot.sh` | `scripts/pod_entry.sh` (`stop_pod`, the watchdog) | arms the max-minutes watchdog and a 20-minute idle watchdog first, then runs `pod_recv.py` | v1's job, repo clone, status files and result packing dropped |
| `wenart2/paint/zimage.py` | `wenart/polish/zimage.py` | Z-Image-Turbo + ControlNet Union 2.1 backend: load once, `paint()` | memory plan, bf16 loading from pinned local snapshots, VAE tiling, OOM retry, and the img2img-with-control path (sigma tail, `sigma0 * noise + (1 - sigma0) * x0`) kept; text-to-image added (init None); prompts encoded per call with an LRU cache, text encoder kept on the CPU unless 14 GiB are free; anchor, presumed_bad, `ensure_ready`, stats and the runner interface dropped |
| `wenart2/paint/schedule.py` | `wenart/polish/schedule.py` | sigma tail and sigma0 in numpy | code unchanged (docstring only) |
| `wenart2/hfcache.py` | `wenart/hfcache.py` | `local_snapshot`: cache-only folder of a pinned HF snapshot | code unchanged; `HF_HOME` is `/opt/wenart2/hf` |
| `wenart2/paint/models.py`, `wenart2/paint/configs/controlnet_union_2.1/` | `wenart/polish/polish.yaml` (`models:`), `wenart/polish/configs/controlnet_union_2.1/` | model ids, pinned revisions, vendored ControlNet config; the pod's pip pins | yaml became a plain Python dict (no PyYAML on the pod); config.json byte-identical (sha256 tested), SOURCE.md paths edited |
| `wenart2/paint/controls.py` | `wenart/polish/controls.py` (`depth_control`, `geometry_control`) | control images from the guide's `depth.png` and `lines.png` | depth formula unchanged; `geometry` now reads the lines image (minority colour = line) instead of the index/depth/normal passes; canny and region dropped; sizes rounded up to 16 |
| `wenart2/paint/kept.py` | `wenart/gate/edges.py` (`blurred_gray`, `canny_blurred`, `distance_to`, `recall`, `TEST_FACTOR`) | "geometry kept": share of the lines with a render edge within 3 px | one function over the lines image instead of v1's geometry passes, regions and thresholds file; Canny numbers (blur 1.5, 25/75 x 0.5, radius 3) as v1's gate |
| `scripts/pod_start.sh` | `scripts/pod_setup_polish.sh` (venv, constraints, GPU check, `snapshot_download`) | one script on the pod: venv over the image's torch, models by revision, then the server | v1's job/phase/summary machinery, vLLM and gate parts dropped; venv at `/opt/wenart2/venv`; opencv and PyYAML not installed (the server needs neither) |
| `tests/test_paint_zimage.py`, `tests/test_paint_schedule.py` | `tests/test_polish_zimage.py`, `tests/test_polish_parts.py` (schedule tests) | CPU tests with a fake torch/diffusers; sigma tests | fake kept (call signatures of diffusers 0.40.0); tests rewritten for the new interface; schedule tests unchanged |
| `wenart2/render/cameras.py` (lens, eye height) | `wenart/blender/cameras.py` (`CAMERA_HEIGHT`, the 18 mm wide lens of Milestone 8 on a 36 mm sensor) | interior camera basics: wide lens, eye height | only the two numbers; eye height 1.5 m (v1 1.4 m); none of v1's camera search, scoring or furniture checks (the v2 candidate scoring, the exterior framing and the frame shapes are new code, nothing lifted). Test: `tests/test_cameras.py` |
| `wenart2/render/guide_bpy.py` (render settings) | `wenart/blender/render.py` (Cycles CPU, OIDN denoise, passes read back from EXR with Blender's bundled OpenImageIO, no compositor) | how to get Z, Normal and Object Index out of Blender 5.2.2 in the background | idea only, no code copied; Blender 5.2.2 writes multilayer EXR as one subimage per pass (found here); own tone map instead of v1's AgX look and per-camera metering. Test: `tests/test_guide.py` (blender marker) |
| `wenart2/render/guide_bpy.py` (light rig) | `wenart/blender/lighting.py` (sun lamp plus sky world, soft sun) | one sun lamp and a sky colour world | no portals, no room rig, no mood table; sun 3.5 W/m2 in Blender units (v1 used 1000 W/m2 with a matching exposure). Test: `tests/test_guide.py` |
| `wenart2/ingest/extract.py` (`decode_cad_text`) | `wenart/textfold.py` (`decode_cad_text`, with `wenart/cad_text.py`'s idea of decoding every text once) | turns `\U+00DC` and `%%c %%d %%p` into the real characters; ezdxf leaves them in MTEXT | only the one function and its two regexes; v1's whole-document walker, `fold_ascii` and the word tables are not taken; applied to each text as it is read. Test: `tests/test_ingest.py::test_decode_cad_text` |
| `wenart2/ingest/run.py` (`convert`) | `wenart/ingest/dwg.py` (`_convert`) | DWG to DXF with `dwg2dxf -y -o`, never `--as` (v1 measured an empty model space with it) | the tool path comes from `wenart2.tools.dwg2dxf()`; v1's cache, audit, version and magic-number code is dropped; an empty model space is refused in `ingest()` (no drawable entity). Test: the `golden` tests in `tests/test_ingest.py` |

## Decisions on the rest of the stock-take (2026-12-18)

| v1 piece | decision | why |
|---|---|---|
| `projects/real*` (20 DWGs, briefs, style photos) | taken into `golden/` by `scripts/make_golden.sh` | the golden set; out of git while this repository is public |
| `results/reading_corrections.jsonl`, `results/reading_truth/real*.json` | taken into `golden/truth/` | the 100 corrections for the scoreboard (Step 2) |
| `results/baseline/latest/final/`, `results/final/` | previews taken into `golden/<p>/v1_renders/` | the v1-against-v2 sheets |
| `wenart/blender/architect_lessons.json`, the corrections | distilled into `docs/drawing_conventions.md` | hints in the reader's prompt, never rules |
| `results/read_bakeoff/p0/` | read, not copied | its numbers chose the reader (Opus and Fable tie at 81 %); its prompts forbid coordinates, v2's ask for them |
| `wenart/ingest/dxf_extract.py`, `wenart/sheets/` | not taken | tied to the rule reader's model; v2's extract and split are new and small |
| `wenart/units.py` | later (Step 2) | area and length texts for the brief checks |
| `wenart/reading_check/elevation.py` | later (Step 2), as an idea | the scoreboard's facade check; the code hangs on v1's sheet reader |
| `wenart/gate/` beyond the edge recall | not taken | depth and mask gates need more models; the edge recall is the "kept" number for now |
| `wenart/polish/prompt.py`, `wenart/style/` | not taken yet | v2's prompts are short; one style line per project comes from the v1 briefs |
| `wenart2/paint/prompts.py`, `wenart2/paint/views.py` | none (new code) | prompts from the brief and the camera; the per-view seed and refine driver | nothing lifted from v1; the refine numbers (1.4, strength 0.375, control 0.8, 0.02) are the brief's |
| `assets/references/` (93 Pexels photos) | later (Step 3) | style references for models that take a reference image; Z-Image cannot |
| `scripts/gpu_run.py` job runner, `scripts/jobs/` | not taken | v2 calls one small paint server; no job scripts |
| `wenart/ingest` decision logic, `defaults.yaml`, reading-check gates, the Blender build, v1's `CLAUDE.md` rules | never | the brief says so |
