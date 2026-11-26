"""SVG cleaning before parsing (SPEC §4.1.2): the same code locally and online.

The bytes are decompressed (``.svgz``, bounded), parsed with defusedxml (entity declarations and external entities
refused), and stripped of scripts, foreign objects, event attributes, ``@import`` rules and every reference that
leaves the document. svgelements only ever sees the cleaned tree, serialised again.
"""

from __future__ import annotations

import io
import re
import zlib
from collections import Counter
from dataclasses import dataclass, field
from xml.etree.ElementTree import Element, tostring

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from slotfit.importers.base import ImportFailure

SVGZ_LIMIT = 100 * 1024 * 1024  # [bytes] decompressed .svgz files beyond this are refused
SVGZ_CHUNK = 64 * 1024
GZIP_MAGIC = b"\x1f\x8b"
SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
INKSCAPE_NS = "http://www.inkscape.org/namespaces/inkscape"
HREF_ATTRS = ("href", f"{{{XLINK_NS}}}href")
REMOVED_TAGS = {"script": "scripts removed", "foreignObject": "foreign objects removed"}
URL_RE = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.I)
IMPORT_RE = re.compile(r"@import[^;]*;?", re.I)
ENTITY_MESSAGE = "this SVG declares XML entities; save it again as plain SVG"
LAYER_ATTR = "data-slotfit-layer"
HIDDEN_ATTR = "data-slotfit-hidden"


DRAWABLE = {"path", "line", "polyline", "polygon", "rect", "circle", "ellipse", "text", "image", "use"}
LENGTH_RE = re.compile(r"^\s*([-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)\s*([a-zA-Z%]*)\s*$")
MM_PER: dict[str, float] = {
    "mm": 1.0,
    "cm": 10.0,
    "in": 25.4,
    "pt": 25.4 / 72,
    "pc": 25.4 / 6,
    "q": 0.25,
    "px": 25.4 / 96,
    "": 25.4 / 96,
}
ABSOLUTE = {"mm", "cm", "in", "pt", "pc", "q"}


@dataclass
class Cleaned:
    data: bytes
    counts: Counter[str] = field(default_factory=Counter)
    mm_per_unit: float = 25.4 / 96  # millimetres per user unit
    height: float = 0.0  # [user units] the height of the page, for the Y flip
    absolute: bool = False  # width/height were given in absolute units (mm, cm, in, pt)


def _length(text: str | None) -> tuple[float, str] | None:
    if not text:
        return None
    m = LENGTH_RE.match(text)
    if not m:
        return None
    return float(m.group(1)), m.group(2).lower()


def normalise_root(root: Element) -> tuple[float, float, bool]:
    """Compute millimetres per user unit from width/height and the viewBox, then make the viewport the viewBox (so
    svgelements maps user units 1:1 and never converts units itself). Returns (mm per unit, page height, absolute)."""
    width, height = _length(root.get("width")), _length(root.get("height"))
    vb = [float(v) for v in re.split(r"[\s,]+", root.get("viewBox", "").strip()) if v] if root.get("viewBox") else []
    absolute = any(x is not None and x[1] in ABSOLUTE for x in (width, height))
    if len(vb) == 4 and vb[2] > 0 and vb[3] > 0:
        if width is not None and width[1] in MM_PER:
            k = width[0] * MM_PER[width[1]] / vb[2]
        elif height is not None and height[1] in MM_PER:
            k = height[0] * MM_PER[height[1]] / vb[3]
        else:
            k = MM_PER["px"]
        root.set("width", repr(vb[2]))
        root.set("height", repr(vb[3]))
        return k, vb[3], absolute
    k = MM_PER["px"]
    page_h = 0.0
    if width is not None and width[1] in MM_PER:
        root.set("width", repr(width[0] * MM_PER[width[1]] / k))
    if height is not None and height[1] in MM_PER:
        page_h = height[0] * MM_PER[height[1]] / k
        root.set("height", repr(page_h))
    return k, page_h, absolute


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def decompress(data: bytes, name: str) -> bytes:
    """Gunzip as a stream, refusing more than 100 MB of output (a small file must not unpack into gigabytes)."""
    d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    out = io.BytesIO()
    view = memoryview(data)
    for start in range(0, len(view), SVGZ_CHUNK):
        chunk = d.decompress(view[start : start + SVGZ_CHUNK], SVGZ_LIMIT + 1 - out.tell())
        out.write(chunk)
        while d.unconsumed_tail:
            if out.tell() > SVGZ_LIMIT:
                break
            out.write(d.decompress(d.unconsumed_tail, SVGZ_LIMIT + 1 - out.tell()))
        if out.tell() > SVGZ_LIMIT:
            raise ImportFailure(f"{name}: the compressed SVG unpacks to more than 100 MB; refused")
    out.write(d.flush(SVGZ_LIMIT + 1 - out.tell()))
    if out.tell() > SVGZ_LIMIT:
        raise ImportFailure(f"{name}: the compressed SVG unpacks to more than 100 MB; refused")
    return out.getvalue()


def _style_has_hidden(el: Element) -> tuple[bool, bool]:
    """(display:none, visibility:hidden) from attributes and the inline style."""
    display = el.get("display", "")
    visibility = el.get("visibility", "")
    for decl in el.get("style", "").split(";"):
        if ":" in decl:
            k, v = decl.split(":", 1)
            k, v = k.strip().lower(), v.strip().lower()
            if k == "display":
                display = v
            elif k == "visibility":
                visibility = v
    return display.strip().lower() == "none", visibility.strip().lower() in ("hidden", "collapse")


def _clean_urls(text: str, counts: Counter[str]) -> str:
    def repl(m: re.Match[str]) -> str:
        if m.group(2).strip().startswith("#"):
            return m.group(0)
        counts["external references ignored"] += 1
        return "none"

    return URL_RE.sub(repl, text)


def clean(data: bytes, name: str) -> Cleaned:
    if data[:2] == GZIP_MAGIC:
        data = decompress(data, name)
    try:
        root = fromstring(data, forbid_dtd=False, forbid_entities=True, forbid_external=True)
    except DefusedXmlException as exc:
        raise ImportFailure(f"{name}: {ENTITY_MESSAGE}") from exc
    except Exception as exc:  # ParseError and friends
        raise ImportFailure(f"{name}: not a readable SVG file ({exc})") from exc
    if local(root.tag) != "svg":
        raise ImportFailure(f"{name}: not an SVG file (root element <{local(root.tag)}>)")
    counts: Counter[str] = Counter()
    _walk(root, counts, layer="", hidden=False)
    k, page_h, absolute = normalise_root(root)
    return Cleaned(tostring(root, encoding="utf-8"), counts, k, page_h, absolute)


def _walk(el: Element, counts: Counter[str], layer: str, hidden: bool) -> None:
    # attributes of this element
    for attr in list(el.attrib):
        name = local(attr)
        if name.lower().startswith("on"):
            del el.attrib[attr]
            counts["event attributes removed"] += 1
            continue
        if attr in HREF_ATTRS or name == "href":
            ref = el.attrib[attr].strip()
            tag = local(el.tag)
            ok = ref.startswith("#") or (tag == "image" and ref.lower().startswith("data:"))
            if not ok:
                counts["external references ignored"] += 1
                if tag in ("image", "use"):
                    el.set("data-slotfit-remove", "1")
                del el.attrib[attr]
            continue
        value = el.attrib[attr]
        if "url(" in value.lower():
            el.attrib[attr] = _clean_urls(value, counts)
    display_none, vis_hidden = _style_has_hidden(el)
    if local(el.tag) == "g":
        if el.get(f"{{{INKSCAPE_NS}}}groupmode") == "layer" and el.get(f"{{{INKSCAPE_NS}}}label"):
            layer = el.get(f"{{{INKSCAPE_NS}}}label", layer)
        elif el.get("id"):
            layer = el.get("id", layer)
    now_hidden = hidden or display_none or vis_hidden
    if el.get("visibility", "").strip().lower() == "visible" or "visibility:visible" in el.get("style", "").replace(" ", ""):
        now_hidden = hidden or display_none
    el.set(LAYER_ATTR, layer)
    if now_hidden:
        el.set(HIDDEN_ATTR, "1")
        if local(el.tag) in DRAWABLE:
            counts["hidden elements ignored"] += 1
    if local(el.tag) == "style" and el.text:
        text = el.text
        n_imports = len(IMPORT_RE.findall(text))
        if n_imports:
            counts["CSS @import rules removed"] += n_imports
            text = IMPORT_RE.sub("", text)
        el.text = _clean_urls(text, counts)
    for child in list(el):
        tag = local(child.tag)
        if tag in REMOVED_TAGS:
            el.remove(child)
            counts[REMOVED_TAGS[tag]] += 1
            continue
        _walk(child, counts, layer, now_hidden)
        if child.get("data-slotfit-remove"):
            el.remove(child)
