"""Where the outside programs live (LibreDWG's dwg2dxf, Blender). Installed by scripts/cloud-setup.sh."""
import os
import shutil
from pathlib import Path

CACHE = Path.home() / ".cache" / "wenart2"


def _find(env: str, cached: Path, name: str) -> str | None:
    for cand in (os.environ.get(env), str(cached), shutil.which(name), f"/workspace/tools/blender/{name}"):
        if cand and Path(cand).is_file() and os.access(cand, os.X_OK):
            return cand
    return None


def dwg2dxf() -> str | None:
    """Path of LibreDWG's dwg2dxf (env WENART2_DWG2DXF wins), or None."""
    return _find("WENART2_DWG2DXF", CACHE / "libredwg" / "bin" / "dwg2dxf", "dwg2dxf")


def blender() -> str | None:
    """Path of the Blender binary (env WENART2_BLENDER wins), or None."""
    return _find("WENART2_BLENDER", CACHE / "blender" / "blender-bin", "blender")
