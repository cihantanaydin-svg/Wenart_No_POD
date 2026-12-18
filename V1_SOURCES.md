# What came from v1

v1: github.com/cihantanaydin-svg/WenArt_RUN, branch `Fable_2nd`, commit `a4697dd` (2026-12-18).

| v2 path | v1 path | what it does in v2 | what changed |
|---|---|---|---|
| `scripts/cloud-setup.sh` | `scripts/cloud-setup.sh`, `scripts/pod_setup.sh` (Blender pin) | builds LibreDWG 0.14 (pinned commit, the INSERT-attribute patch) and fetches Blender 5.2.2 (sha256 checked) in the cloud session | new home `~/.cache/wenart2`; v1's PDF and OCR packages dropped; Blender added so guide passes render here on the CPU |
| `wenart2/ingest/extract.py` (`decode_cad_text`) | `wenart/textfold.py` (`decode_cad_text`, with `wenart/cad_text.py`'s idea of decoding every text once) | turns `\U+00DC` and `%%c %%d %%p` into the real characters; ezdxf leaves them in MTEXT | only the one function and its two regexes; v1's whole-document walker, `fold_ascii` and the word tables are not taken; applied to each text as it is read. Test: `tests/test_ingest.py::test_decode_cad_text` |
| `wenart2/ingest/run.py` (`convert`) | `wenart/ingest/dwg.py` (`_convert`) | DWG to DXF with `dwg2dxf -y -o`, never `--as` (v1 measured an empty model space with it) | the tool path comes from `wenart2.tools.dwg2dxf()`; v1's cache, audit, version and magic-number code is dropped; an empty model space is refused in `ingest()` (no drawable entity). Test: the `golden` tests in `tests/test_ingest.py` |
