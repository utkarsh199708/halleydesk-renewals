"""A tiny, dependency-free PDF writer for the sample policy schedule.

One A4 page. The Latin text is Helvetica (WinAnsiEncoding); any line that holds a character
outside latin-1 (a name in Devanagari, say) is drawn with an embedded TrueType font that covers
both scripts, written as UTF-16BE hex through a ``Type0 /Identity-H`` font. The output is a valid
PDF 1.4 file (header, objects, xref table, trailer) so a browser's built-in viewer shows it inline.
The page says in capital letters that it is not a real policy.

The embedded font is Mukta (Latin and Devanagari, SIL Open Font License 1.1); see
``Mukta-OFL.txt`` beside this module. Glyphs are mapped code point by code point, so complex
Devanagari conjuncts are not shaped; a name is still printed in Devanagari, not as ``?``.
"""

from __future__ import annotations

import struct
import zlib
from functools import lru_cache
from pathlib import Path
from typing import Any

SAMPLE_LINE = "SAMPLE. NOT A VALID POLICY."

_FONT_PATH = Path(__file__).with_name("Mukta-Regular.ttf")

_COVER_NAMES = {
    "comprehensive": "Comprehensive (own damage and third party)",
    "own_damage": "Own damage only",
    "third_party": "Third party only",
}
_ADDON_NAMES = {
    "zero_dep": "Zero depreciation",
    "roadside_assistance": "Roadside assistance",
    "engine_protect": "Engine protect",
    "consumables": "Consumables",
}


def _plain(text: str) -> str:
    """The text with the rupee sign spelled out (the embedded font has no rupee glyph either)."""
    return text.replace("₹", "Rs ")


def _esc(text: str) -> str:
    """Escape Latin text for a PDF literal string. Helvetica has no rupee sign, so spell it out."""
    text = text.encode("latin-1", "replace").decode("latin-1")
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _needs_unicode(text: str) -> bool:
    """True when the text holds a character outside latin-1 and must use the embedded font."""
    try:
        text.encode("latin-1")
        return False
    except UnicodeEncodeError:
        return True


def _utf16_hex(text: str) -> str:
    """The text as a PDF hex string: each code point as four hex digits (big-endian UTF-16)."""
    return text.encode("utf-16-be").hex().upper()


def _inr(amount: Any) -> str:
    """Whole rupees in Indian digit grouping."""
    text = str(int(amount or 0))
    if len(text) <= 3:
        return text
    head, tail, parts = text[:-3], text[-3:], []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts + [tail])


def _date_text(value: Any) -> str:
    """2026-12-26 as 26 Dec 2026; anything else as it is."""
    from datetime import date

    try:
        return date.fromisoformat(str(value)[:10]).strftime("%d %b %Y").lstrip("0")
    except ValueError:
        return str(value or "-")


# --------------------------------------------------------------------------
# The embedded TrueType font (Mukta, SIL OFL 1.1): enough of the ``cmap`` and
# ``hmtx`` tables to map a code point to a glyph and its advance width.
# --------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _font_data() -> dict[str, Any]:
    """The tables of the embedded font, read once: raw bytes, units, cmap and advance widths."""
    raw = _FONT_PATH.read_bytes()
    num_tables = struct.unpack(">H", raw[4:6])[0]
    tables: dict[str, int] = {}
    for index in range(num_tables):
        record = 12 + index * 16
        tag = raw[record : record + 4].decode("latin-1")
        _, offset, _length = struct.unpack(">III", raw[record + 4 : record + 16])
        tables[tag] = offset

    head = tables["head"]
    units = struct.unpack(">H", raw[head + 18 : head + 20])[0]
    bbox = struct.unpack(">hhhh", raw[head + 36 : head + 44])
    hhea = tables["hhea"]
    ascent, descent = struct.unpack(">hh", raw[hhea + 4 : hhea + 8])
    num_metrics = struct.unpack(">H", raw[hhea + 34 : hhea + 36])[0]
    num_glyphs = struct.unpack(">H", raw[tables["maxp"] + 4 : tables["maxp"] + 6])[0]

    widths = _advances(raw, tables["hmtx"], num_glyphs, num_metrics)
    return {
        "raw": raw,
        "units_per_em": units,
        "bbox": bbox,
        "ascent": ascent,
        "descent": descent,
        "cmap": _unicode_cmap(raw, tables["cmap"]),
        "widths": widths,
    }


def _advances(raw: bytes, hmtx: int, num_glyphs: int, num_metrics: int) -> list[int]:
    """The advance width of every glyph, in font units. The last metric covers the trailing glyphs."""
    widths = []
    for gid in range(num_glyphs):
        metric = min(gid, num_metrics - 1)
        widths.append(struct.unpack(">H", raw[hmtx + 4 * metric : hmtx + 4 * metric + 2])[0])
    return widths


def _unicode_cmap(raw: bytes, cmap: int) -> dict[int, int]:
    """A code point to glyph-id map from the Unicode subtables (format 12 preferred, then 4)."""
    count = struct.unpack(">H", raw[cmap + 2 : cmap + 4])[0]
    subtables = []
    for index in range(count):
        record = cmap + 4 + index * 8
        platform, _encoding = struct.unpack(">HH", raw[record : record + 4])
        offset = cmap + struct.unpack(">I", raw[record + 4 : record + 8])[0]
        subtables.append((platform, offset))
    for fmt in (12, 4):
        for _platform, offset in subtables:
            if struct.unpack(">H", raw[offset : offset + 2])[0] != fmt:
                continue
            mapping = _cmap_format12(raw, offset) if fmt == 12 else _cmap_format4(raw, offset)
            if mapping:
                return mapping
    return {}


def _cmap_format4(raw: bytes, offset: int) -> dict[int, int]:
    """The BMP code points of a format 4 subtable."""
    seg_x2 = struct.unpack(">H", raw[offset + 6 : offset + 8])[0]
    seg_count = seg_x2 // 2
    ends = [struct.unpack(">H", raw[offset + 14 + 2 * i : offset + 16 + 2 * i])[0] for i in range(seg_count)]
    starts = [struct.unpack(">H", raw[offset + 16 + seg_x2 + 2 * i : offset + 18 + seg_x2 + 2 * i])[0] for i in range(seg_count)]
    deltas = [struct.unpack(">h", raw[offset + 16 + 2 * seg_x2 + 2 * i : offset + 18 + 2 * seg_x2 + 2 * i])[0] for i in range(seg_count)]
    ranges = [struct.unpack(">H", raw[offset + 16 + 3 * seg_x2 + 2 * i : offset + 18 + 3 * seg_x2 + 2 * i])[0] for i in range(seg_count)]
    mapping: dict[int, int] = {}
    for index in range(seg_count):
        for code in range(starts[index], ends[index] + 1):
            if ranges[index] == 0:
                gid = (code + deltas[index]) & 0xFFFF
            else:
                address = offset + 16 + 3 * seg_x2 + 2 * index + ranges[index] + 2 * (code - starts[index])
                gid = struct.unpack(">H", raw[address : address + 2])[0]
                if gid:
                    gid = (gid + deltas[index]) & 0xFFFF
            if gid:
                mapping[code] = gid
    return mapping


def _cmap_format12(raw: bytes, offset: int) -> dict[int, int]:
    """The code points of a format 12 subtable (supplementary planes included)."""
    groups = struct.unpack(">I", raw[offset + 12 : offset + 16])[0]
    mapping: dict[int, int] = {}
    for index in range(groups):
        record = offset + 16 + index * 12
        start, end, start_gid = struct.unpack(">III", raw[record : record + 12])
        for code in range(start, end + 1):
            mapping[code] = start_gid + (code - start)
    return mapping


def _embedded_font_objects(code_points: list[int]) -> list[bytes]:
    """The five PDF objects (7..11) of the embedded font, for exactly the code points used."""
    data = _font_data()
    cmap, widths, units = data["cmap"], data["widths"], data["units_per_em"]

    used = sorted({code for code in code_points if code in cmap})
    max_cid = max(used) if used else 0

    widths_parts = [f"{code} [{round(widths[cmap[code]] * 1000 / units)}]" for code in used]
    width_array = ("[" + " ".join(widths_parts) + "]").encode("latin-1") if widths_parts else b"[]"

    # /CIDToGIDMap: two bytes per CID from 0 to the highest code point, big-endian glyph id (0 = missing).
    cid_map = bytearray(2 * (max_cid + 1))
    for code in used:
        gid = cmap[code]
        cid_map[2 * code] = (gid >> 8) & 0xFF
        cid_map[2 * code + 1] = gid & 0xFF

    x_min, y_min, x_max, y_max = data["bbox"]
    descriptor = (
        f"<< /Type /FontDescriptor /FontName /Mukta-Regular /Flags 32 "
        f"/FontBBox [{x_min} {y_min} {x_max} {y_max}] /ItalicAngle 0 "
        f"/Ascent {data['ascent']} /Descent {data['descent']} /CapHeight 700 /StemV 80 "
        f"/FontFile2 11 0 R >>"
    ).encode("latin-1")
    font_bytes = data["raw"]
    cid_map_stream = b"<< /Length " + str(len(cid_map)).encode() + b" >>\nstream\n" + bytes(cid_map) + b"\nendstream"
    packed = zlib.compress(font_bytes, 9)  # no font-subsetting library is a dependency, so the file is deflated
    font_stream = (
        b"<< /Length " + str(len(packed)).encode() + b" /Length1 " + str(len(font_bytes)).encode()
        + b" /Filter /FlateDecode >>\nstream\n" + packed + b"\nendstream"
    )
    return [
        b"<< /Type /Font /Subtype /Type0 /BaseFont /Mukta-Regular /Encoding /Identity-H /DescendantFonts [8 0 R] >>",
        (
            b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Mukta-Regular "
            b"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
            b"/FontDescriptor 9 0 R /DW 1000 /W " + width_array + b" /CIDToGIDMap 10 0 R >>"
        ),
        descriptor,
        cid_map_stream,
        font_stream,
    ]


def build_policy_pdf(policy: dict[str, Any]) -> bytes:
    """The sample policy schedule for a policy as returned by ``issue_policy``."""
    owner = policy.get("owner") or {}
    vehicle = policy.get("vehicle") or {}
    dealer = policy.get("dealer") or {}
    premium = policy.get("premium") or {}
    car = " ".join(str(part) for part in (vehicle.get("make"), vehicle.get("model"), vehicle.get("variant")) if part)
    addons = ", ".join(_ADDON_NAMES.get(code, code) for code in policy.get("addons") or []) or "None"
    cover = policy.get("cover_type", "")

    rows: list[tuple[str, str]] = [
        ("Policy number", str(policy.get("policy_number", "-"))),
        ("Insurer", str(policy.get("insurer_name") or policy.get("insurer_code") or "-")),
        ("Cover", _COVER_NAMES.get(cover, cover or "-")),
        ("Add-ons", addons),
        ("Policyholder", str(owner.get("name", "-"))),
        ("Vehicle", f"{car or '-'}  |  {vehicle.get('registration_number', '-')}"),
        ("Period of insurance", f"{_date_text(policy.get('start_date'))} to {_date_text(policy.get('end_date'))}"),
        ("Insured declared value", f"Rs {_inr(policy['idv'])}" if policy.get("idv") else "Not applicable"),
        ("No Claim Bonus", f"{policy.get('ncb_percent', 0)}%"),
        ("Own damage premium", f"Rs {_inr(premium.get('own_damage'))}"),
        ("No Claim Bonus discount", f"- Rs {_inr(premium.get('ncb_discount'))}"),
        ("Add-on premium", f"Rs {_inr(premium.get('addons'))}"),
        ("Third party premium", f"Rs {_inr(premium.get('third_party'))}"),
        ("GST", f"Rs {_inr(premium.get('gst'))}"),
        ("Total premium paid", f"Rs {_inr(premium.get('total'))}"),
        ("Renewed through", str(dealer.get("dealer_name") or "-")),
    ]
    person = policy.get("qualified_person") or {}
    if person.get("person_id") and person.get("name"):
        # ``role`` is always present: a person only reaches the policy through ``clean_person``,
        # which requires a role in QUALIFIED_ROLES, so there is no fallback to invent here.
        rows.append((f"Qualified person ({person['role']})", f"{person['name']}  |  ID {person['person_id']}"))
    return _schedule_pdf(
        "MOTOR INSURANCE - POLICY SCHEDULE (SAMPLE)",
        "Demo document made by the Ria Renewals simulator, standing in for the v2.0 platform.",
        rows,
        "Every detail in this demo is synthetic. No insurer issued this document.",
    )


def _schedule_pdf(title: str, subtitle: str, rows: list[tuple[str, str]], footer: str) -> bytes:
    lines: list[tuple[int, int, str, int, str]] = []  # (x, y, text, size, font)
    lines.append((50, 800, SAMPLE_LINE, 14, "F2"))
    lines.append((50, 778, title, 14, "F2"))
    lines.append((50, 760, subtitle, 9, "F1"))
    y = 725
    for label, value in rows:
        lines.append((50, y, label, 10, "F1"))
        lines.append((230, y, value, 11, "F1"))
        y -= 24
    lines.append((50, y - 10, footer, 9, "F1"))
    lines.append((50, y - 30, SAMPLE_LINE, 12, "F2"))

    # Latin lines stay Helvetica literal strings; a line with a character outside latin-1 goes
    # through the embedded font as a UTF-16BE hex string.
    code_points: set[int] = set()
    planned: list[tuple[int, int, str, int, str, bool]] = []
    for x, yy, text, size, font in lines:
        plain = _plain(text)
        if _needs_unicode(plain):
            code_points.update(map(ord, plain))
            planned.append((x, yy, plain, size, font, True))
        else:
            planned.append((x, yy, plain, size, font, False))

    content = ["0.6 w 50 752 m 545 752 l S"]
    for x, yy, text, size, font, unicode in planned:
        if unicode:
            content.append(f"BT /F3 {size} Tf {x} {yy} Td <{_utf16_hex(text)}> Tj ET")
        else:
            content.append(f"BT /{font} {size} Tf {x} {yy} Td ({_esc(text)}) Tj ET")
    stream = "\n".join(content).encode("latin-1")

    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R /F2 6 0 R" + (b" /F3 7 0 R" if code_points else b"") + b" >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    ]
    if code_points:  # the font is embedded only when some line needs it
        objs += _embedded_font_objects(sorted(code_points))

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n".encode() + b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)
