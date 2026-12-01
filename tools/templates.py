"""Patch the game's XML TextAssets while borrowing unchanged bytes from the installation."""
import hashlib
import re
import struct
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.parsers import expat
from xml.sax.saxutils import escape, quoteattr

from delta import align


ATTR = re.compile(rb"""\s+([\w:.-]+)\s*=\s*(["'])(.*?)\2""", re.DOTALL)
TAG_NAME = re.compile(rb"<[\w:.-]+")
ASSET_NAMES = {342: "Tiles", 350: "PassiveItemTemplates", 352: "Default",
               355: "MeleeWeaponTemplates", 359: "English", 360: "RangedWeaponTemplates"}


def attributes_in(data, pos):
    """Return raw value spans and the first byte after the opening tag."""
    name = TAG_NAME.match(data, pos)
    if name is None:
        raise ValueError("Expected an XML start tag")
    cursor = name.end()
    spans = {}
    while True:
        match = ATTR.match(data, cursor)
        if match is None:
            end = re.match(rb"\s*/?>", data[cursor:cursor + 100])
            if end is None:
                raise ValueError("Could not locate the end of the XML start tag")
            return spans, cursor + end.end()
        spans[match[1].decode("ascii")] = (match.start(3), match.end(3), match[2])
        cursor = match.end()


def asset_table(plan):
    src = plan.source
    _, size, version, base = struct.unpack_from(">IIII", src)
    if version != 9 or size != len(src) or src[20:27] != b"4.7.2f1":
        raise ValueError("Expected Pixel Piracy's Unity 4.7.2f1 resources.assets")
    count, = struct.unpack_from("<I", src, 40)
    result = {}
    for row in range(44, 44 + count * 20, 20):
        path_id, offset, length, _, cls, _ = struct.unpack_from("<iIIiHH", src, row)
        if path_id not in ASSET_NAMES:
            continue
        start = base + offset
        name_size, = struct.unpack_from("<I", src, start)
        name = src[start + 4:start + 4 + name_size].decode("utf-8")
        if cls != 49 or name != ASSET_NAMES[path_id]:
            raise ValueError(f"Unexpected TextAsset {path_id}: {name}")
        field = start + 4 + align(name_size, 4)
        text_size, = struct.unpack_from("<I", src, field)
        if field + 4 + align(text_size, 4) > start + length:
            raise ValueError(f"Invalid TextAsset length at {path_id}")
        result[path_id] = row, start, length, field + 4, text_size
    return base, result


def attribute_changes(data, rows):
    """Resolve selectors using decoded XML values, then edit only their quoted spans."""
    selectors = defaultdict(list)
    for id_attr, ident, attr, old, new in rows:
        selectors[(id_attr, ident)].append((attr, old, new))
    found = set()
    changes = []
    parser = expat.ParserCreate()

    def start_tag(_tag, attrs):
        for id_attr, ident in attrs.items():
            selector = (id_attr, ident)
            if selector not in selectors:
                continue
            if selector in found:
                raise ValueError(f"Ambiguous XML selector {selector}")
            found.add(selector)
            spans, _ = attributes_in(data, parser.CurrentByteIndex)
            for attr, old, new in selectors[selector]:
                if attrs.get(attr) != old or not isinstance(new, str):
                    raise ValueError(f"Source value differs at {selector} attribute {attr}")
                lo, hi, q = spans[attr]
                escaped = escape(new, {q.decode(): "&quot;" if q == b'"' else "&apos;",
                                       "\n": "&#10;", "\r": "&#13;", "\t": "&#9;"})
                changes.append((lo, hi, [escaped.encode("utf-8")]))

    parser.StartElementHandler = start_tag
    parser.Parse(data, True)
    if selectors.keys() - found:
        raise ValueError(f"Missing XML selectors {selectors.keys() - found}")
    return sorted(changes)


def string_table(data):
    """Read localized XML with byte spans for copying original English node contents."""
    starts, ends = [], []
    parser = expat.ParserCreate()

    def start_tag(tag, _attrs):
        if tag == "String":
            pos = parser.CurrentByteIndex
            starts.append(attributes_in(data, pos)[1])

    def end_tag(tag):
        if tag == "String":
            ends.append(parser.CurrentByteIndex)

    parser.StartElementHandler, parser.EndElementHandler = start_tag, end_tag
    parser.Parse(data, True)
    nodes = ET.fromstring(data).findall("String")
    if len(nodes) != len(starts) or len(nodes) != len(ends):
        raise ValueError("Expected a flat localization XML table")
    return [(e.attrib["Key"], "".join(e.itertext()).strip(), lo, hi)
            for e, lo, hi in zip(nodes, starts, ends)]


def reverse_changes(plan, assets, aliases, zh_xml):
    _, _, _, pos, size = assets[352]
    default = plan.source[pos:pos + size]
    _, _, _, en_pos, en_size = assets[359]
    english = string_table(plan.source[en_pos:en_pos + en_size])
    existing = string_table(default)
    chinese = {e.attrib["Key"]: "".join(e.itertext()).strip()
               for e in ET.parse(zh_xml).getroot().findall("String")}
    keys = {r[0] for r in existing}
    seen = {r[1] for r in existing}
    if len(seen) != len(existing) or len(keys) != len(existing):
        raise ValueError("Duplicate key or reverse lookup value in the original Default table")
    additions, fragments = {}, []

    def add(english_text, zh, key=None, source_span=None):
        if not english_text or english_text in seen:
            return
        if not zh or english_text != english_text.strip():
            raise ValueError(f"Invalid reverse translation for {english_text!r}")
        if key is None or key in keys:
            suffix = hashlib.sha256(english_text.encode("utf-8")).hexdigest()[:20]
            key = "PPCN_ALIAS_" + suffix
            if key in keys or key in chinese or key in seen:
                raise ValueError(f"Alias key collision for {english_text!r}")
            additions[key] = zh
        if source_span is None:
            raw = escape(english_text).encode("utf-8")
            i = plan.source.find(raw)
            source_span = (i, len(raw)) if i >= 0 else raw
        fragments.extend([(f"\n\t<String Key={quoteattr(key)}>").encode("utf-8"),
                          source_span, b"</String>"])
        seen.add(english_text)
        keys.add(key)

    for key, value, lo, hi in english:
        if value and value not in seen:
            if key not in chinese:
                raise ValueError(f"Missing Chinese translation for {key!r}")
            add(value, chinese[key], key, (en_pos + lo, hi - lo))
    for value, zh in sorted(aliases.items()):
        add(value, zh)
    close = default.rindex(b"</StringFile>")
    return ([(close, close, fragments + [b"\n"])] if fragments else []), additions


def write_object(plan, base, meta, changes):
    row, start, size, text_pos, old_len = meta
    new_len = old_len
    for lo, hi, pieces in changes:
        new_len += sum(len(p) if isinstance(p, bytes) else p[1] for p in pieces) - (hi - lo)
    plan.pad(8)
    destination = plan.end
    plan.copy(start, text_pos - 4 - start)
    plan.add(struct.pack("<I", new_len))
    cursor = 0
    for lo, hi, pieces in changes:
        if not cursor <= lo <= hi <= old_len:
            raise ValueError("Overlapping or invalid XML changes")
        plan.copy(text_pos + cursor, lo - cursor)
        for piece in pieces:
            if isinstance(piece, bytes):
                plan.add(piece)
            else:
                plan.copy(*piece)
        cursor = hi
    plan.copy(text_pos + cursor, old_len - cursor)
    plan.add(bytes((-new_len) % 4))
    tail = text_pos + align(old_len, 4)
    plan.copy(tail, start + size - tail)
    plan.write(row + 4, struct.pack("<II", destination - base, plan.end - destination))


def patch_templates(plan, attributes, aliases, zh_xml=None):
    """Apply before patch_unity on the same Delta. It finalizes the Unity file length.

    The return value contains extra key/Chinese pairs for the external Chinese.xml.
    Each attribute row is [pathID, selector attribute, selector value, field, old, new].
    """
    if zh_xml is None:
        zh_xml = Path(__file__).resolve().parents[1] / "translations" / "Chinese.xml"
    base, assets = asset_table(plan)
    grouped = defaultdict(list)
    for path_id, *fields in attributes:
        if path_id not in assets or path_id in (352, 359):
            raise ValueError(f"Unsupported template TextAsset {path_id}")
        grouped[path_id].append(fields)
    edits = {}
    for path_id, rows in grouped.items():
        _, _, _, pos, size = assets[path_id]
        edits[path_id] = attribute_changes(plan.source[pos:pos + size], rows)
    edits[352], additions = reverse_changes(plan, assets, aliases, zh_xml)
    for path_id, changes in sorted(edits.items()):
        if changes:
            write_object(plan, base, assets[path_id], changes)
    return additions
