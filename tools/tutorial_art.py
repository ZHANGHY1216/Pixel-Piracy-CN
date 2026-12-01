"""Install the original Chinese illustrated guide in the game's 16 tutorial slots."""
from pathlib import Path
import struct
import zlib


ART = Path(__file__).resolve().parents[1] / "translations" / "tutorial-art"
# STATE.TutorialPictures in level0/4818 lists these textures in page order.
PICTURES = (533, 546, 975, 1212, 888, 921, 389, 443,
            524, 890, 950, 805, 1207, 425, 758, 488)
MIP_BYTES = 2796204


def patch_tutorial_art(plan):
    """Add sixteen fixed-length pixel writes, preserving all texture metadata."""
    source = plan.source
    size, version, base = struct.unpack_from(">III", source, 4)
    if (plan.name != "PixelPiracy_Data/sharedassets1.assets" or
            version != 9 or size != len(source) or source[20:27] != b"4.7.2f1"):
        raise ValueError("Unsupported tutorial texture container")
    count, = struct.unpack_from("<I", source, 40)
    targets = {}
    for index in range(count):
        obj, offset, length, _, kind, _ = struct.unpack_from("<iIIiHH", source, 44 + 20 * index)
        if obj in PICTURES:
            if kind != 28 or length != 64 + MIP_BYTES:
                raise ValueError(f"Unexpected Texture2D at object {obj}")
            targets[obj] = base + offset
    if set(PICTURES) != set(targets):
        raise ValueError("Incomplete tutorial picture list")
    for page, obj in enumerate(PICTURES, 1):
        start = targets[obj]
        n, = struct.unpack_from("<I", source, start)
        name = source[start + 4:start + 4 + n]
        shape = struct.unpack_from("<4I", source, start + 8)
        pixels, = struct.unpack_from("<I", source, start + 60)
        if name != str(page).encode("ascii") or shape != (1024, 512, MIP_BYTES, 5) or pixels != MIP_BYTES:
            raise ValueError(f"Unexpected layout for tutorial picture {page}")
        image = zlib.decompress((ART / f"{page:02}.argb.z").read_bytes())
        if len(image) != MIP_BYTES:
            raise ValueError(f"Invalid ARGB32 mip chain for picture {page}")
        plan.write(start + 64, image)
