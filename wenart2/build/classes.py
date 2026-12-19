"""Part classes, pass indices and mask colours (no shapely, so Blender can import it)."""

CLASSES = ["wall", "floor", "ceiling", "roof", "glass", "frame", "door", "balcony", "railing", "stair", "ground", "furniture"]
PASS_INDEX = {c: i + 1 for i, c in enumerate(CLASSES)}  # 0 = background (sky)
MASK_COLOURS = {
    "wall": (230, 230, 230), "floor": (140, 90, 40), "ceiling": (250, 250, 120), "roof": (200, 40, 40),
    "glass": (60, 140, 255), "frame": (20, 60, 160), "door": (60, 200, 60), "balcony": (255, 150, 0),
    "railing": (255, 0, 200), "stair": (0, 200, 200), "ground": (80, 120, 60), "furniture": (150, 60, 200),
}
