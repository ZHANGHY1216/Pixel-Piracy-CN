"""Localize selected managed string operands while preserving gameplay identifiers."""
import struct
from delta import align
from shop import patch_shop

def unpack(data, fmt, pos):
    return struct.unpack_from("<" + fmt, data, pos)[0]

def encode_length(n):
    if n < 0x80:
        return bytes([n])
    if n < 0x4000:
        return (n | 0x8000).to_bytes(2, "big")
    return (n | 0xc0000000).to_bytes(4, "big")

def read_string(src, offset):
    prefix = src[offset]
    size = 1 if prefix < 128 else (2 if prefix < 192 else 4)
    length = int.from_bytes(src[offset:offset + size], "big") & {1:127, 2:16383, 4:0x1fffffff}[size]
    return src[offset + size:offset + size + length - 1].decode("utf-16le")

def patch_methods(plan, rows):
    src = plan.source
    pe = unpack(src, "I", 0x3c)
    opt = pe + 24
    if src[pe:pe+4] != b"PE\0\0" or unpack(src, "H", opt) != 0x10b:
        raise ValueError("Expected the Windows PE32 managed assembly")
    section_table = opt + unpack(src, "H", pe+20)
    sections = []
    for i in range(unpack(src, "H", pe+6)):
        pos = section_table + 40*i
        virtual_size, rva, size, raw = struct.unpack_from("<IIII", src, pos+8)
        sections.append((pos, rva, virtual_size, raw, size))
    def file_offset(address):
        for _, rva, _, raw, size in sections:
            if rva <= address < rva + size:
                return raw + address - rva
        raise ValueError(f"Unmapped RVA {address}")
    cli = file_offset(unpack(src, "I", opt+96+14*8))
    md = file_offset(unpack(src, "I", cli+8))
    md_size = unpack(src, "I", cli+12)
    pos = md + 16 + unpack(src, "I", md+12)
    ns = unpack(src, "H", pos+2)
    pos += 4
    streams = {}
    for _ in range(ns):
        off, size = struct.unpack_from("<II", src, pos)
        end = src.find(b"\0", pos+8, pos+48)
        if end < 0:
            raise ValueError("Invalid metadata stream name")
        name = src[pos+8:end].decode("ascii")
        streams[name] = (pos-md, off, size)
        pos = align(end+1, 4)
    header_size = min(x[1] for x in streams.values())
    header = bytearray(src[md:md+header_size])
    tables = md + streams["#~"][1]
    heap_flags = src[tables+6]
    heaps = [4 if heap_flags & mask else 2 for mask in (1,2,4)]
    strings, guid, blob = heaps
    valid = unpack(src,"Q",tables+8)
    pos = tables + 24
    counts = [0]*64
    for t in range(64):
        if valid & (1<<t):
            counts[t] = unpack(src,"I",pos)
            pos += 4
    def ix(t): return 2 if counts[t] < 65536 else 4
    def coded(tables, bits): return 2 if max(counts[i] for i in tables) < (1<<(16-bits)) else 4
    resolution_scope = coded((0,26,35,1),2)
    type_def_or_ref = coded((2,1,27),2)
    sizes = [2+strings+3*guid, resolution_scope+2*strings,
             4+2*strings+type_def_or_ref+ix(4)+ix(6),
             ix(4), 2+strings+blob, ix(6), 8+strings+blob+ix(8)]
    methods = pos + sum(counts[i]*sizes[i] for i in range(6))
    def code_start(token):
        method = file_offset(unpack(src,"I",methods+((token & 0xffffff)-1)*sizes[6]))
        return method + (1 if src[method] & 3 == 2 else (unpack(src,"H",method)>>12)*4)

    rows = [*rows, *patch_shop(plan, code_start)]
    # Localize the displayed equipment slot without changing its internal enum-like string.
    slot = code_start(0x060015b6) + 0x90
    if src[slot] != 0x6f or src[slot+5] != 0x72:
        raise ValueError("Unexpected equipment title path")
    plan.write(slot, b"\x28"+struct.pack("<I",0x060011f5))

    # Animal and breakable-object names use templates. The other branch displays
    # a personal name. Reuse its identical setter after translating the template.
    animal = code_start(0x060012c6)
    setter = src[animal+0x19ad:animal+0x19b2]
    if (setter[0]!=0x6f or setter!=src[animal+0x19c4:animal+0x19c9]
            or src[animal+0x19b2:animal+0x19b7]!=b"\x38\x12\0\0\0"):
        raise ValueError("Unexpected creature label branches")
    plan.write(animal+0x19ad, b"\x28"+struct.pack("<I",0x060011f8))
    plan.write(animal+0x19b3, struct.pack("<i",0x19c4-0x19b7))
    user_header, us, old_size = streams["#US"]
    extra = bytearray()
    allocated = {}
    seen = {}
    for token_hex, offset_hex, original, translated in rows:
        token, offset = int(token_hex,16), int(offset_hex,16)
        if token >> 24 != 6 or not 0 < (token & 0xffffff) <= counts[6]:
            raise ValueError(f"Invalid method {token_hex}")
        start = code_start(token)
        site = start + offset
        if src[site] != 0x72 or src[site+4] != 0x70:
            raise ValueError(f"Expected ldstr at {token_hex}:{offset_hex}")
        old_index = unpack(src,"I",site+1) & 0xffffff
        if read_string(src, md+us+old_index) != original:
            raise ValueError(f"Unexpected source at {token_hex}:{offset_hex} ({original!r})")
        if site in seen:
            if seen[site] != translated:
                raise ValueError(f"Conflicting translations at {token_hex}:{offset_hex}")
            continue
        seen[site] = translated
        if translated not in allocated:
            allocated[translated] = old_size + len(extra)
            encoded = translated.encode("utf-16le")
            special = any(ord(c) > 0x7e or ord(c) in (*range(1,9),*range(14,32),0x27,0x2d) for c in translated)
            extra.extend(encode_length(len(encoded)+1) + encoded + bytes([special]))
        index = allocated[translated]
        if index >= 1<<24: raise ValueError("User string heap is full")
        plan.write(site+1,struct.pack("<I",0x70000000 | index))
    extra.extend(bytes((-len(extra))%4))
    for name,(head,off,size) in streams.items():
        if name == "#US":
            struct.pack_into("<I",header,head+4,size+len(extra))
        elif off > us:
            struct.pack_into("<I",header,head,off+len(extra))
    # Keep the old metadata and every unrelated instruction intact. Source ranges
    # used to construct the enlarged metadata are copied from the player's file.
    sec, va, _, raw, size = sections[-1]
    if raw+size != len(src) or src[sec:sec+6] != b".reloc":
        raise ValueError("Unsupported final section layout")
    plan.pad(4)
    new_md = plan.end
    plan.add(header)
    plan.copy(md+header_size, us+old_size-header_size)
    plan.add(extra)
    plan.copy(md+us+old_size,md_size-us-old_size)
    vsize=plan.end-raw
    plan.pad(unpack(src,"I",opt+36))
    new_raw=plan.end-raw
    plan.write(cli+8,struct.pack("<II",va+new_md-raw,md_size+len(extra)))
    plan.write(sec+8,struct.pack("<I",vsize))
    plan.write(sec+16,struct.pack("<I",new_raw))
    plan.write(sec+36,struct.pack("<I",(unpack(src,"I",sec+36) & ~0x02000000)|0x40000040))
    plan.write(opt+8,struct.pack("<I",unpack(src,"I",opt+8)+new_raw-size))
    plan.write(opt+56,struct.pack("<I",align(va+vsize,unpack(src,"I",opt+32))))
    plan.write(opt+64,bytes(4))

