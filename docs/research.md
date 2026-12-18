# Research: image models and floor-plan-to-render products

Read on 2026-12-18 by the researcher. How far to trust each row:

- **official**: read on the Hugging Face or GitHub page itself.
- **third party / unconfirmed**: from search-result snippets only. The vendor sites (bfl.ai, ai.google.dev,
  developers.openai.com, fal.ai, maket.ai, mnml.ai, chaos.com and others) could not be opened from this session.
  Do not rely on closed-model prices or product claims until someone opens the vendor page.
- NS = the official page does not state it.

## Table 1. Image models

| Model | Exact id | Licence (outputs / weights) | Price or VRAM | How it takes structure | Max resolution | Env key | Link | Confirmed? |
|---|---|---|---|---|---|---|---|---|
| Z-Image-Turbo (6B) | `Tongyi-MAI/Z-Image-Turbo` | Apache-2.0; both OK | fits in 16 GB | generation only; Z-Image-Edit "to be released" | NS (example 1024²) | none | https://huggingface.co/Tongyi-MAI/Z-Image-Turbo | official |
| Z-Image-Turbo Fun ControlNet Union | `alibaba-pai/Z-Image-Turbo-Fun-Controlnet-Union-2.1` (newest file `...2.1-2602-8steps.safetensors`) | Apache-2.0; both OK | NS (lite file 1.9 GB) | one control per pass: canny, depth, pose, MLSD, HED; scribble (2601), gray (2602); inpaint. No reference image. | trained 512–1536 px; tile models to 2048² | none | https://huggingface.co/alibaba-pai/Z-Image-Turbo-Fun-Controlnet-Union-2.1 | official |
| Qwen-Image-Edit-2511 (20B) | `Qwen/Qwen-Image-Edit-2511` | Apache-2.0; both OK | NS (20B BF16: a big GPU) | edits an input image; examples pass 2 images; no ControlNet on the card | NS | none | https://huggingface.co/Qwen/Qwen-Image-Edit-2511 | official |
| Qwen-Image ControlNet Union (for base Qwen-Image) | `InstantX/Qwen-Image-ControlNet-Union` | Apache-2.0 (snippet) | NS | canny, soft edge, depth, pose; nothing says it works with Edit-2511 | NS | none | https://huggingface.co/InstantX/Qwen-Image-ControlNet-Union | third party |
| Qwen-Image-2.1 (7B) | `Qwen/Qwen-Image-2.1` | Qwen Research License: research only | NS | generation and editing, up to 10 reference images | NS | none | https://huggingface.co/Qwen/Qwen-Image-2.1 | official (licence, 10 images) |
| FLUX.2 [dev] (32B) | `black-forest-labs/FLUX.2-dev` | weights non-commercial; outputs "any purpose including commercial" (§2(d)); §2(e) asks for content filtering | H100-class; a 4-bit run on a 4090 is mentioned | single and multi-reference editing | NS | none (HF gated) | https://huggingface.co/black-forest-labs/FLUX.2-dev ; https://raw.githubusercontent.com/black-forest-labs/flux2/main/model_licenses/LICENSE-FLUX-DEV | official |
| FLUX.2-dev Fun ControlNet Union | `alibaba-pai/FLUX.2-dev-Fun-Controlnet-Union` | flux-dev non-commercial (snippet) | NS | canny, HED, depth, pose, MLSD; scribble and gray (2602) | NS | none | https://huggingface.co/alibaba-pai/FLUX.2-dev-Fun-Controlnet-Union | third party |
| FLUX.2 [klein] 4B | `black-forest-labs/FLUX.2-klein-4B` | Apache-2.0; both OK | about 13 GB | text-to-image and multi-reference edit in one model; no ControlNet | NS (example 1024²) | none | https://huggingface.co/black-forest-labs/FLUX.2-klein-4B | official |
| FLUX.2 [klein] 9B | `black-forest-labs/FLUX.2-klein-9B` | FLUX Non-Commercial (weights) | about 29 GB | same as 4B | NS | none | https://huggingface.co/black-forest-labs/FLUX.2-klein-9B | official |
| FLUX.1 Kontext [dev] (12B) | `black-forest-labs/FLUX.1-Kontext-dev` | weights non-commercial; outputs usable commercially (card) | NS | one input image plus text | NS | none | https://huggingface.co/black-forest-labs/FLUX.1-Kontext-dev | official |
| HunyuanImage-3.0-Instruct (80B) | `tencent/HunyuanImage-3.0-Instruct` | "other", terms not on the card | at least 8×80 GB | image edit, up to 3 input images | NS | none | https://huggingface.co/tencent/HunyuanImage-3.0-Instruct | official (specs) |
| Gemini 3 Pro Image (Nano Banana Pro) | `gemini-3-pro-image` (GA 2026-05-28, per Google Cloud snippet); preview id `gemini-3-pro-image-preview` | closed | about $0.134 per 1K–2K image, $0.24 at 4K (third party; one snippet says less) | edit with reference images; limit not found | up to 4K | `GEMINI_API_KEY` (name assumed) | https://ai.google.dev/gemini-api/docs/pricing | unconfirmed |
| Gemini 3.1 Flash Image (Nano Banana 2) | `gemini-3.1-flash-image` | closed | about $0.10 at 2K (third party arithmetic) | edit with input images | up to 4K | `GEMINI_API_KEY` | https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-image | unconfirmed |
| OpenAI gpt-image-1.5 | `gpt-image-1.5` | closed | about $0.009 / $0.034 / $0.133 per 1024² (low / medium / high); a snippet says shutdown was set for 2026-12-01 | edit with input images | NS | `OPENAI_API_KEY` | https://developers.openai.com/api/docs/models/gpt-image-1.5 | unconfirmed |
| OpenAI gpt-image-2 | `gpt-image-2` (id from third-party pages) | closed | about $0.05 medium 1024² (third party) | edit | NS | `OPENAI_API_KEY` | (official page not opened) | unconfirmed |
| Seedream 5.0 Pro (ByteDance) | reseller ids, e.g. `bytedance/seedream-5.0-pro` | closed | $0.035–0.075 per image (resellers) | edit with up to 10 reference images | above 2.36 MP billed higher | BytePlus key or `FAL_KEY` (names unconfirmed) | https://runware.ai/docs/models/bytedance-seedream-5-0-pro.md | unconfirmed |
| Other 2026 open editors | `FireRedTeam/FireRed-Image-Edit-1.0`, Meituan LongCat-Image-Edit | not checked | not checked | not checked | not checked | none | https://huggingface.co/FireRedTeam/FireRed-Image-Edit-1.0 | unconfirmed |

Third-party ranking (not a structure-keeping test): Artificial Analysis open-weights editing board,
https://artificialanalysis.ai/image/leaderboard/editing/open-weights: HunyuanImage 3.0 Instruct 1223,
FLUX.2 klein 9B 1166, Qwen-Image-Edit-2511 1162.

## Table 2. Products that turn floor plans or CAD into renders

All rows are third party (search snippets); no vendor page could be opened. No public sample images were found.

| Product | Takes | Gives | Automatic or person | Price | Turnaround | Link |
|---|---|---|---|---|---|---|
| Plan2Render | AutoCAD drawings, PDF, images; multi-sheet sets | interior and exterior renders | self-serve, apparently automatic | not found | not found | https://plan2render.ai/ |
| CADGPT (ArchitectGPT) | DWG or DXF up to 40 MB; builds 3D from walls, doors, windows | renders by chat; furnished top-down renders | a person prompts | ArchitectGPT $25–149 per month | not found | https://www.architectgpt.io/cadgpt |
| Blue Moon AI | plans as PDF, DWG, DXF; drawings; 3D model | renders | unclear | not found | not found | https://blmn.ai/cad-to-render-ai |
| Rendair AI | DWG or DXF exports | textured renders from 2D lines | self-serve | 20 free credits; paid not found | not found | https://rendair.ai/use-cases/cad-to-render |
| Maket | own plan generator or uploaded plans | floor plans and 3D home renders | self-serve | $20 per month (300 credits); render = 10 credits | not found | https://www.maket.ai/pricing |
| mnml.ai | sketches, photos, floor plans, CAD lines, 3D views | interior and exterior renders | self-serve | sources conflict: $29–199 per month | not found | https://mnml.ai/pricing |
| Veras (Chaos / EvolveLab) | a viewport from Revit, SketchUp, Rhino, Archicad | renders | a person in a 3D program | about $29 per month | not found | https://www.chaos.com/veras |
| Snaptrude | DWG to trace over; AI render of a 3D view | renders, 3D model | a person traces and models | not found | about 20 s per render | https://help.snaptrude.com/en/articles/10330126-create-ai-render |
| RoomSketcher | a plan drawn in the app | interior renders | a person draws | about $12 per month | not found | https://help.roomsketcher.com/hc/en-us/articles/38254525118237-How-Much-Does-an-AI-Render-Cost |
| Planner 5D | a plan in the app | renders | person | $4.99–33 per month | not found | https://www.capterra.com/p/164022/Planner-5D/pricing/ |
| Homestyler | a plan in the app | 1K, 2K, 4K renders | person | 2K $0.99, 4K $1.99 | not found | https://www.homestyler.com/solution/whyhomestyler_planner5d |
| Coohom | own app | renders | person | not found | not found | https://www.capterra.co.uk/compare/164022/192882/planner-5d/vs/coohom |
| Rayon | sketch or image | visuals, vector tracing | person | free tier; paid on request | not found | https://rayon.design/pricing |
| ArchiVinci | images (floor-plan input not confirmed) | renders | self-serve | $39 or $79 per month | not found | https://archivinci.com/llms.txt |
| Visoid | (floor-plan input not confirmed) | renders | self-serve | free tier; about $23 per month | not found | https://visoid.com/pricing |
| PromeAI | (floor-plan input not confirmed) | renders | self-serve | $9.90–79 per month | not found | https://www.softwares.com/software/promeai/pricing |
| BoxBrownie | DWG, vector PDF or image | 3D renders | a human service | from about $350 per render | about 2 weeks | https://www.boxbrownie.com/renders |
| Finch, getfloorplan | nothing found | | | | | |

## FLUX.2 klein 4B: confirmed on 2026-12-18

Read on the official pages themselves (all **official**), for the paint bake-off against Z-Image-Turbo:

- Repo `black-forest-labs/FLUX.2-klein-4B`, not gated. Pinned revision `e7b7dc27f91deacad38e78976d1f2b499d76a294`
  (last modified 2026-02-24): https://huggingface.co/black-forest-labs/FLUX.2-klein-4B
  (revision from https://huggingface.co/api/models/black-forest-labs/FLUX.2-klein-4B).
- Licence Apache-2.0 (card header, card text "Fully open under Apache 2.0", and `LICENSE.md` in the repo). The 9B
  sibling is non-commercial; the 4B is not. The card encourages inference filters for NSFW and protected content.
- Pipeline class `Flux2KleinPipeline` (`model_index.json`; text encoder Qwen3, `is_distilled: true`). It is in
  diffusers tag v0.37.0 and absent in v0.36.0, so 0.37.0 is the lowest version; the pod's pin 0.40.0 has it
  (exported in `__init__.py`): https://github.com/huggingface/diffusers/blob/v0.40.0/src/diffusers/pipelines/flux2/pipeline_flux2_klein.py,
  docs https://huggingface.co/docs/diffusers/api/pipelines/flux2. The card's own line is "pip install git+https://github.com/huggingface/diffusers.git" (no version named).
- Input images: `pipe(image=<PIL image or a list of PIL images>, prompt=...)`. The card shows only a text-to-image
  call; the multi-image form is from the pipeline source above (docstring and code). Each input is shrunk to at most
  1024 x 1024 pixels of area and must be at least 64 px on a side with an aspect ratio of at most 8
  (`Flux2ImageProcessor.check_image_input`). With no height/width the output takes the size of the (last) input.
  The pages state no limit on the number of images; the source loops over any list.
- Steps and guidance: the card example uses `num_inference_steps=4`, `guidance_scale=1.0`. For the distilled
  checkpoint `guidance_scale` is ignored (the source logs a warning above 1.0); the pipeline default (50, 4.0) is for the base models.
- Resolution: the card example is 1024 x 1024 ("1024 by default for the best results" in the source); height and
  width are rounded to multiples of 16 (the source warns otherwise). No hard maximum is stated on either page.
- VRAM: "fits in ~13GB VRAM", RTX 3090/4070 and above (card). The card example uses `enable_model_cpu_offload()`.
  Files: transformer 7.75 GB, text encoder 8.04 GB, VAE 0.17 GB; the repo also holds a 7.75 GB single-file copy of the
  transformer (`flux-2-klein-4b.safetensors`) that diffusers does not need.
- Not stated by any official page: how well it keeps drawn geometry (no ControlNet; the guide image is only a
  reference), and whether more than one style photo helps. Only a GPU run can show that.

## What matters

- Bake-off candidates among open models: (a) Z-Image-Turbo + Fun ControlNet Union 2.1 (real depth, canny and scribble
  control, Apache-2.0, cheap, but no reference image); (b) FLUX.2 [klein] 4B (Apache-2.0, 13 GB, multi-reference
  edit, so guide and style reference both go in, but no ControlNet); (c) Qwen-Image-Edit-2511 (Apache-2.0,
  multi-image edit). FLUX.2 [dev] is the strongest open editor, but its weights are non-commercial.
- Keys and what each would add: `GEMINI_API_KEY` adds Gemini 3 Pro Image and 3.1 Flash Image (about $0.10–0.13 an
  image); `OPENAI_API_KEY` adds gpt-image-1.5 / gpt-image-2; a BytePlus key or `FAL_KEY` adds Seedream 5 Pro
  (about $0.035–0.075). Key names and prices are unconfirmed.
- Closest products to "DWG in, client renders out, no person": Plan2Render, CADGPT, Blue Moon AI, Rendair AI. None
  is confirmed on price or quality, and none shows a full Turkish permit set with sections and elevations.
