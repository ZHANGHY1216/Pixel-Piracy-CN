"""Describe an offline translation patch using small writes and source-copy ranges."""
import base64
import hashlib
import mmap
import struct
from pathlib import Path

def align(value, boundary):
    return (value + boundary - 1) // boundary * boundary

def b64(data):
    return base64.b64encode(data).decode("ascii")

class Delta:
    def __init__(self, root, relative_path):
        self.name = relative_path
        self.file = (Path(root) / relative_path).open("rb")
        self.source = mmap.mmap(self.file.fileno(), 0, access=mmap.ACCESS_READ)
        self.end = len(self.source)
        self.edits = {}
        self.tail = []

    def close(self):
        self.source.close()
        self.file.close()

    def write(self, offset, data):
        if not 0 <= offset <= len(self.source) - len(data):
            raise ValueError(f"Invalid write to {self.name} at {offset}")
        if offset in self.edits:
            raise ValueError(f"Duplicate edit at {offset}")
        self.edits[offset] = bytes(data)

    def add(self, data):
        if data:
            self.tail.append(bytes(data))
            self.end += len(data)

    def copy(self, pos, size):
        if pos < 0 or size < 0 or pos + size > len(self.source):
            raise ValueError("Invalid source range")
        if size:
            self.tail.append((pos, size))
            self.end += size

    def pad(self, boundary):
        self.add(bytes(align(self.end, boundary) - self.end))

    def manifest(self):
        h = hashlib.sha256()
        view = memoryview(self.source)
        last = 0
        edits = []
        for pos, data in sorted(self.edits.items()):
            if pos < last:
                raise ValueError("Overlapping patch records")
            h.update(view[last:pos])
            h.update(data)
            edits.append([pos, b64(data)])
            last = pos + len(data)
        h.update(view[last:])
        append = []
        for op in self.tail:
            if isinstance(op, tuple):
                pos, size = op
                h.update(view[pos:pos + size])
                append.append({"copy": [pos, size]})
            else:
                h.update(op)
                append.append({"data": b64(op)})
        return dict(path=self.name, before=hashlib.sha256(view).hexdigest(),
                    after=h.hexdigest(), edits=edits, append=append)

def unity_string(value):
    data = value.encode("utf-8")
    return struct.pack("<I", len(data)) + data + bytes((-len(data)) % 4)

def patch_unity(plan, text_assets, labels, font_links):
    src = plan.source
    _, file_size, version, base = struct.unpack_from(">IIII", src)
    if version != 9 or len(src) != file_size or src[20:27] != b"4.7.2f1":
        raise ValueError(f"Unexpected Unity format in {plan.name}")
    count, = struct.unpack_from("<I", src, 40)
    objects = {}
    for i in range(count):
        row = 44 + i * 20
        obj, start, size, _, cls, _ = struct.unpack_from("<iIIiHH", src, row)
        objects[obj] = (row, base + start, size, cls)
    def string_at(pos):
        length, = struct.unpack_from("<I", src, pos)
        return src[pos + 4:pos + 4 + length].decode("utf-8")
    changes = {}
    for obj, replacement in text_assets.items():
        _, pos, _, cls = objects[int(obj)]
        if cls != 49:
            raise ValueError(f"Expected TextAsset at {obj}")
        name = string_at(pos)
        offset = len(unity_string(name))
        original = string_at(pos + offset)
        changes.setdefault(int(obj), []).append((offset, original, replacement))
    for _, obj, offset, expected, value in labels:
        changes.setdefault(obj, []).append((offset, expected, value))
    for obj, items in sorted(changes.items()):
        row, pos, size, _ = objects[obj]
        plan.pad(8)
        start = plan.end
        cursor = 0
        for offset, original, translated in sorted(items):
            old = unity_string(original)
            if offset < cursor or offset + len(old) > size or string_at(pos + offset) != original:
                raise ValueError(f"Unexpected original text in {plan.name}:{obj}:{offset}")
            plan.copy(pos + cursor, offset - cursor)
            plan.add(unity_string(translated))
            cursor = offset + len(old)
        plan.copy(pos + cursor, size - cursor)
        plan.write(row + 4, struct.pack("<II", start - base, plan.end - start))
    for link in font_links:
        _, pos, size, cls = objects[link["object"]]
        offset = link["offset"]
        if (cls != 114 or offset + 4 > size or
                struct.unpack_from("<i", src, pos + offset)[0] != link["old"]):
            raise ValueError(f"Unexpected font link {link}")
        plan.write(pos + offset, struct.pack("<i", link["new"]))
    plan.write(4, struct.pack(">I", plan.end))

