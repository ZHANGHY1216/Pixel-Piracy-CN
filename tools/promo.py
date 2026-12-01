"""Apply the Chinese wishlist caption to the native logo texture and its mips."""
import hashlib
import struct
import zlib
from pathlib import Path


MASK = Path(__file__).resolve().parents[1] / "translations" / "promo-mask.xor.z"
PIXEL_SHA256 = "18b948760353eb56fb7d87d7bb16bfdc1f6167f5b1bb19b120b9c867c46481c5"


def patch_promo(plan):
    src = plan.source
    if plan.name != "PixelPiracy_Data/sharedassets1.assets":
        raise ValueError("Unexpected container for the wishlist caption")
    base, = struct.unpack_from(">I", src, 12)
    count, = struct.unpack_from("<I", src, 40)
    for i in range(count):
        obj, offset, size, _, kind, _ = struct.unpack_from("<iIIiHH", src, 44 + 20 * i)
        if obj == 725:
            break
    else:
        raise ValueError("Wishlist texture not found")
    start = base + offset
    name_len, = struct.unpack_from("<I", src, start)
    name = src[start + 4:start + 4 + name_len]
    header = (start + 4 + name_len + 3) & ~3
    width, height, length, fmt = struct.unpack_from("<4I", src, header)
    pixels = header + 56
    if (kind != 28 or name != b"PiracyNoBG_ONLINE" or
            (width, height, length, fmt) != (556, 512, 1517972, 5) or
            pixels + length != start + size or
            hashlib.sha256(src[pixels:pixels + length]).hexdigest() != PIXEL_SHA256):
        raise ValueError("Unexpected wishlist texture layout or content")

    # The mask contains differences for the two captions and their reduced
    # mip levels. All other pixels come from the player's own installation.
    mask = zlib.decompress(MASK.read_bytes())
    cursor = previous_end = 0
    while cursor < len(mask):
        offset, size = struct.unpack_from("<II", mask, cursor)
        cursor += 8
        if not size or offset < previous_end or offset + size > length or cursor + size > len(mask):
            raise ValueError("Invalid wishlist pixel mask")
        delta = mask[cursor:cursor + size]
        original = src[pixels + offset:pixels + offset + size]
        plan.write(pixels + offset, bytes(a ^ b for a, b in zip(original, delta)))
        cursor += size
        previous_end = offset + size
