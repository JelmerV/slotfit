"""PDF and PDF-based Illustrator import (SPEC §4.1.3): the vector paths of one page, in points → mm."""

from __future__ import annotations

import io
import itertools
from typing import Any

from pdfminer.pdfdevice import PDFDevice
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFSyntaxError
from pdfminer.pdftypes import resolve1
from pdfminer.psparser import PSLiteral

from slotfit.geom import Line, Pt, same_point
from slotfit.importers.base import ImportFailure, ImportOptions, KindHint, RawDrawing, RawSegment
from slotfit.importers.curves import flatten_cubic

PT_TO_MM = 25.4 / 72.0


def _hex(colour: Any, space: Any) -> str:
    """A PDF colour (gray, RGB or CMYK numbers) as #rrggbb."""
    try:
        if isinstance(colour, int | float):
            v = round(max(0.0, min(1.0, float(colour))) * 255)
            return f"#{v:02x}{v:02x}{v:02x}"
        values = [float(c) for c in colour]
    except (TypeError, ValueError):
        return ""
    if len(values) == 1:
        v = round(max(0.0, min(1.0, values[0])) * 255)
        return f"#{v:02x}{v:02x}{v:02x}"
    if len(values) == 3:
        r, g, b = (round(max(0.0, min(1.0, x)) * 255) for x in values)
        return f"#{r:02x}{g:02x}{b:02x}"
    if len(values) == 4:
        c, m, y, k = (max(0.0, min(1.0, x)) for x in values)
        r, g, b = (round(255 * (1 - x) * (1 - k)) for x in (c, m, y))
        return f"#{r:02x}{g:02x}{b:02x}"
    return ""


class _Interpreter(PDFPageInterpreter):
    """Resolves the property list of a marked-content sequence (optional content groups = PDF layers)."""

    def do_BDC(self, tag: Any, props: Any) -> None:
        if isinstance(props, PSLiteral):
            table = resolve1(self.resources.get("Properties", {})) or {}
            props = resolve1(table.get(props.name, {}))
        super().do_BDC(tag, props)


class _Device(PDFDevice):
    def __init__(self, rsrcmgr: PDFResourceManager, raw: RawDrawing, tol_pt: float) -> None:
        super().__init__(rsrcmgr)
        self.raw = raw
        self.tol = tol_pt
        self.layers: list[str] = []
        self.texts = 0
        self.images = 0

    def begin_tag(self, tag: Any, props: Any = None) -> None:
        name = ""
        if getattr(tag, "name", "") == "OC" and isinstance(props, dict):
            raw_name = resolve1(props.get("Name", b""))
            name = raw_name.decode("utf-8", "replace") if isinstance(raw_name, bytes) else str(raw_name or "")
        self.layers.append(name)

    def end_tag(self) -> None:
        if self.layers:
            self.layers.pop()

    def render_string(self, textstate: Any, seq: Any, ncs: Any, graphicstate: Any) -> None:
        self.texts += 1

    def render_image(self, name: str, stream: Any) -> None:
        self.images += 1

    def p(self, x: float, y: float) -> Pt:
        assert self.ctm is not None
        a, b, c, d, e, f = self.ctm
        return ((a * x + c * y + e) * PT_TO_MM, (b * x + d * y + f) * PT_TO_MM)

    def paint_path(self, graphicstate: Any, stroke: bool, fill: bool, evenodd: bool, path: Any) -> None:
        if not stroke and not fill:
            return  # clipping paths and invisible paths are ignored
        hint: KindHint = "" if stroke else "engrave"
        colour = _hex(graphicstate.scolor, graphicstate.scs) if stroke else _hex(graphicstate.ncolor, graphicstate.ncs)
        layer = next((name for name in reversed(self.layers) if name), "") or colour
        current: tuple[float, float] | None = None
        start: tuple[float, float] | None = None
        pts_out: list[tuple[Pt, Pt, bool]] = []
        for op in path:
            kind = op[0]
            args = [float(v) for v in op[1:]]
            if kind == "m":
                current = start = (args[0], args[1])
            elif kind == "l" and current is not None:
                nxt = (args[0], args[1])
                pts_out.append((self.p(*current), self.p(*nxt), False))
                current = nxt
            elif kind in ("c", "v", "y") and current is not None:
                if kind == "c":
                    c1, c2, end = (args[0], args[1]), (args[2], args[3]), (args[4], args[5])
                elif kind == "v":
                    c1, c2, end = current, (args[0], args[1]), (args[2], args[3])
                else:
                    c1, c2, end = (args[0], args[1]), (args[2], args[3]), (args[2], args[3])
                flat = flatten_cubic(current, c1, c2, end, self.tol)
                for u, v in itertools.pairwise(flat):
                    pts_out.append((self.p(*u), self.p(*v), True))
                current = end
            elif kind == "h" and current is not None and start is not None:
                pts_out.append((self.p(*current), self.p(*start), False))
                current = start
            elif kind == "re":
                x, y, w, h = args
                corners = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
                for k in range(4):
                    pts_out.append((self.p(*corners[k]), self.p(*corners[(k + 1) % 4]), False))
                current = start = (x, y)
        for a, b, curve in pts_out:
            if not same_point(a, b, 0.0):
                self.raw.segments.append(
                    RawSegment(Line(a, b), layer=layer, colour=colour, entity="path", kind_hint=hint, curve=curve)
                )


class PdfImporter:
    key = "pdf"
    label = "PDF / Illustrator (PDF-compatible)"
    suffixes = (".pdf", ".ai")

    def available(self, options: ImportOptions) -> tuple[bool, str]:
        return True, "built in"

    def accepts(self, data: bytes) -> bool:
        return data[:1024].lstrip().startswith(b"%PDF")

    def read(self, data: bytes, name: str, options: ImportOptions) -> RawDrawing:
        raw = RawDrawing(format="pdf", units="explicit")
        try:
            pages = list(PDFPage.get_pages(io.BytesIO(data)))
        except (PDFSyntaxError, Exception) as exc:  # pdfminer raises many kinds on broken files
            raise ImportFailure(f"{name}: not a readable PDF file ({exc})") from exc
        raw.pages = len(pages)
        if not pages:
            raise ImportFailure(f"{name}: the PDF has no pages")
        if not 1 <= options.page <= len(pages):
            raise ImportFailure(f"{name}: page {options.page} does not exist (the file has {len(pages)} pages)")
        rsrc = PDFResourceManager()
        device = _Device(rsrc, raw, options.curve_tolerance / PT_TO_MM)
        interpreter = _Interpreter(rsrc, device)
        try:
            interpreter.process_page(pages[options.page - 1])
        except Exception as exc:
            raise ImportFailure(f"{name}: page {options.page} could not be read ({exc})") from exc
        if device.texts:
            raw.count("text items not imported", device.texts)
        if device.images:
            raw.count("images not imported", device.images)
        if len(pages) > 1:
            raw.warnings.append(f"the PDF has {len(pages)} pages; page {options.page} was read")
        return raw
