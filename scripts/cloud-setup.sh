#!/bin/bash
# WenArt v2 setup for the Claude Code cloud session (CPU only): Python packages, LibreDWG 0.14, Blender 5.2.2.
# Lifted from v1 scripts/cloud-setup.sh (LibreDWG build and its patch) and scripts/pod_setup.sh (Blender pin).
# Everything lands in ~/.cache/wenart2 and is reused while its stamp matches. Safe to run again.
set -euo pipefail
python3 -m pip install -q --user ezdxf shapely opencv-python-headless pillow numpy pyyaml jsonschema pytest \
  matplotlib requests 2>/dev/null || echo "pip install skipped (packages may already be there)"

LIBREDWG_GIT=https://github.com/LibreDWG/libredwg.git
LIBREDWG_TAG=0.14
LIBREDWG_COMMIT=d9468ae948b8f07a08efa756c19f8916052358c0
LIBREDWG_VERSION_STRING="0.14 d9468ae p1"
LIBREDWG_HOME="$HOME/.cache/wenart2/libredwg"
LIBREDWG_BIN="$LIBREDWG_HOME/bin"
LIBREDWG_SRC="$LIBREDWG_HOME/src"

libredwg_usable() {
  local tool
  for tool in dwg2dxf dwgread dxf2dwg; do
    [ -x "$LIBREDWG_BIN/$tool" ] || return 1
  done
  [ "$(head -1 "$LIBREDWG_BIN/VERSION" 2>/dev/null)" = "$LIBREDWG_VERSION_STRING" ] || return 1
  "$LIBREDWG_BIN/dwg2dxf" --help >/dev/null 2>&1 || return 1
}

# patch_libredwg: one fix on top of the pinned commit (found on real03, 10 Oct 2026). dxf_blocks_write passes its
# BLOCK_HEADER loop index to dxf_block_write, which advances it past the attributes of every INSERT it writes, so
# the blocks after a block with attributed INSERTs were left out of the DXF (real03: the four flats, the stairs,
# the columns). The fix gives dxf_block_write a copy of the index. Only dwg2dxf changes (dxf2dwg does not).
patch_libredwg() {
  git -C "$LIBREDWG_SRC" apply --whitespace=nowarn - <<'LIBREDWG_PATCH'
diff --git a/src/out_dxf.c b/src/out_dxf.c
index 8de1989..ea5e780 100644
--- a/src/out_dxf.c
+++ b/src/out_dxf.c
@@ -3903,7 +3903,12 @@ dxf_blocks_write (Bit_Chain *restrict dat, Dwg_Data *restrict dwg)
           if (dat->version < R_11 && obj == mspace)
             ;
           else
-            error |= dxf_block_write (dat, obj, mspace, pspace, &i);
+            {
+              // dxf_block_write may advance its index past INSERT attribs:
+              // give it a copy so the BLOCK_HEADER scan skips no block.
+              int j = i;
+              error |= dxf_block_write (dat, obj, mspace, pspace, &j);
+            }
         }
     }
 
LIBREDWG_PATCH
}

build_libredwg() {
  rm -rf "$LIBREDWG_SRC"
  mkdir -p "$LIBREDWG_HOME"
  git clone --quiet --depth 1 --branch "$LIBREDWG_TAG" "$LIBREDWG_GIT" "$LIBREDWG_SRC" || return 1
  [ "$(git -C "$LIBREDWG_SRC" rev-parse HEAD)" = "$LIBREDWG_COMMIT" ] || { echo "LibreDWG: unexpected commit"; return 1; }
  git -C "$LIBREDWG_SRC" submodule update --init --depth 1 jsmn >/dev/null 2>&1 || return 1
  patch_libredwg || return 1
  cmake -S "$LIBREDWG_SRC" -B "$LIBREDWG_SRC/build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DDISABLE_WERROR=ON \
    -DENABLE_LTO=OFF -DBUILD_SHARED_LIBS=OFF >/dev/null || return 1
  ninja -C "$LIBREDWG_SRC/build" dwg2dxf dwgread dxf2dwg >/dev/null || return 1
  mkdir -p "$LIBREDWG_BIN"
  install -m 0755 "$LIBREDWG_SRC/build/dwg2dxf" "$LIBREDWG_SRC/build/dwgread" "$LIBREDWG_SRC/build/dxf2dwg" \
    "$LIBREDWG_BIN/" || return 1
  echo "$LIBREDWG_VERSION_STRING" > "$LIBREDWG_BIN/VERSION"
  rm -rf "$LIBREDWG_SRC"
  libredwg_usable
}

if libredwg_usable; then
  echo "LibreDWG $LIBREDWG_VERSION_STRING already in $LIBREDWG_BIN"
elif command -v git >/dev/null && command -v cmake >/dev/null && command -v ninja >/dev/null; then
  if build_libredwg; then
    echo "LibreDWG $LIBREDWG_VERSION_STRING built into $LIBREDWG_BIN"
  else
    echo "LibreDWG build failed: ingest cannot read DWG here"
  fi
else
  echo "LibreDWG not built (git, cmake or ninja missing)"
fi

# Blender (same version and sha256 as v1's pods): the guide passes render here on the CPU, so pods only paint.
BL_VER=5.2.2
BL_SHA=84098912789dc450e95697c4184fb8a90acbe5111c2ba4aede3fecb57806a168
BL_HOME="$HOME/.cache/wenart2/blender"
BL_DIR="$BL_HOME/blender-$BL_VER-linux-x64"
if [ ! -f "$BL_DIR/.ok" ]; then
  mkdir -p "$BL_HOME"
  TAR="$BL_HOME/blender-$BL_VER.tar.xz"
  curl -sSL --retry 3 -o "$TAR" "https://download.blender.org/release/Blender5.2/blender-$BL_VER-linux-x64.tar.xz"
  echo "$BL_SHA  $TAR" | sha256sum -c - >/dev/null
  rm -rf "$BL_DIR" && tar -xJf "$TAR" -C "$BL_HOME" && rm -f "$TAR"
  touch "$BL_DIR/.ok"
fi
ln -sfn "$BL_DIR/blender" "$BL_HOME/blender-bin"
"$BL_DIR/blender" --version 2>/dev/null | head -1 || echo "Blender does not start here (missing system libraries?)"
echo "cloud setup done"
