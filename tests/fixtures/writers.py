"""Test-side writers: a template's parts as DXF, SVG, PDF and LightBurn files, written independently of slotfit's
own exporters (SPEC §13 Formats)."""

from __future__ import annotations

import io
import math

import ezdxf

from slotfit.geom import Arc, Line, Segment
from slotfit.model import Drawing


def _closed_runs(d: Drawing) -> list[tuple[str, int, list[Segment]]]:
    return [(p.label, i, c.segs) for p in d.parts for i, c in enumerate(p.contours)]


def dxf_bytes(d: Drawing, units: int = 4, scale: float = 1.0) -> bytes:
    """Outlines as LINE/ARC entities, holes as LWPOLYLINEs with bulges, full circles as CIRCLE, a layer per part."""
    ezdxf.options.write_fixed_meta_data_for_testing = True
    doc = ezdxf.new("R2010", setup=False)
    doc.header["$INSUNITS"] = units
    msp = doc.modelspace()

    def p(pt: tuple[float, float]) -> tuple[float, float]:
        return (pt[0] / scale, pt[1] / scale)

    for label, index, segs in _closed_runs(d):
        layer = f"PART_{label}"
        if layer not in doc.layers:
            doc.layers.add(layer)
        if len(segs) == 2 and all(isinstance(s, Arc) for s in segs) and segs[0].c == segs[1].c:  # type: ignore[union-attr]
            arc = segs[0]
            assert isinstance(arc, Arc)
            msp.add_circle(p(arc.c), arc.radius / scale, dxfattribs={"layer": layer})
        elif index == 0:
            for s in segs:
                if isinstance(s, Line):
                    msp.add_line(p(s.a), p(s.b), dxfattribs={"layer": layer})
                else:
                    a0, a1 = math.degrees(s.start_angle), math.degrees(s.end_angle)
                    if not s.ccw:
                        a0, a1 = a1, a0
                    msp.add_arc(p(s.c), s.radius / scale, a0, a1, dxfattribs={"layer": layer})
        else:
            pts = [(*p(s.a), math.tan(s.sweep / 4) if isinstance(s, Arc) else 0.0) for s in segs]
            msp.add_lwpolyline(pts, format="xyb", close=True, dxfattribs={"layer": layer})
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode("utf-8")


def _n(v: float) -> str:
    return f"{v:.6f}".rstrip("0").rstrip(".")


def svg_bytes(d: Drawing, unit: str = "mm", dpi: float = 96.0, nested: bool = True, declared: str = "") -> bytes:
    """Parts as SVG elements of several kinds (rect, polygon, relative paths, circles) inside nested transforms.

    ``unit="mm"``: width/height in mm against a viewBox in mm; ``unit="px"``: no units, numbers in px at ``dpi``.
    """
    from slotfit.geom import seg_bbox

    segs_all = [s for p in d.parts for c in p.contours for s in c.segs]
    x0, y0, x1, y1 = seg_bbox(segs_all)
    k = 1.0 if unit == "mm" else dpi / 25.4
    w, h = (x1 - x0) * k, (y1 - y0) * k

    def pt(p: tuple[float, float], dx: float = 0.0, dy: float = 0.0) -> tuple[float, float]:
        return ((p[0] - x0) * k - dx, (y1 - p[1]) * k - dy)

    suffix = declared if declared else ("mm" if unit == "mm" else "")
    size = f'width="{_n(w)}{suffix}" height="{_n(h)}{suffix}"'
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" {size} '
        f'viewBox="0 0 {_n(w)} {_n(h)}">',
        '<g inkscape:groupmode="layer" inkscape:label="Cut" style="stroke:#ff0000;fill:none;stroke-width:0.1">',
    ]
    for n, part in enumerate(d.parts):
        px0, _, _, py1 = part.bbox()
        ox, oy = pt((px0, py1))
        # each part in its own group translated to its top-left corner, with a second nested scale(2) · scale(0.5)
        if nested:
            out.append(
                f'<g id="part{n}" transform="translate({_n(ox)},{_n(oy)})"><g transform="scale(2)"><g transform="scale(0.5)">'
            )
        else:
            out.append(f'<g id="part{n}">')
        dx, dy = (ox, oy) if nested else (0.0, 0.0)
        for i, c in enumerate(part.contours):
            segs = c.segs
            if len(segs) == 2 and all(isinstance(s, Arc) for s in segs):
                arc = segs[0]
                assert isinstance(arc, Arc)
                cx, cy = pt(arc.c, dx, dy)
                out.append(f'<circle cx="{_n(cx)}" cy="{_n(cy)}" r="{_n(arc.radius * k)}"/>')
            elif len(segs) == 4 and all(isinstance(s, Line) for s in segs) and _is_axis_rect(segs):
                bx0, by0, bx1, by1 = seg_bbox(segs)
                ax, ay = pt((bx0, by1), dx, dy)
                out.append(f'<rect x="{_n(ax)}" y="{_n(ay)}" width="{_n((bx1 - bx0) * k)}" height="{_n((by1 - by0) * k)}"/>')
            elif i == 0 and all(isinstance(s, Line) for s in segs) and n % 2 == 0:
                pts = " ".join(f"{_n(a)},{_n(b)}" for a, b in (pt(s.a, dx, dy) for s in segs))
                out.append(f'<polygon points="{pts}"/>')
            else:
                cmds = []
                cur = pt(segs[0].a, dx, dy)
                cmds.append(f"M {_n(cur[0])} {_n(cur[1])}")
                for j, s in enumerate(segs):
                    if j == len(segs) - 1 and isinstance(s, Line):
                        break  # the closing line is implied by z
                    nxt = pt(s.b, dx, dy)
                    rel = (nxt[0] - cur[0], nxt[1] - cur[1])
                    if isinstance(s, Arc):
                        r = s.radius * k
                        large = 1 if abs(s.sweep) > math.pi else 0
                        sweep = 0 if s.ccw else 1
                        cmds.append(f"a {_n(r)} {_n(r)} 0 {large} {sweep} {_n(rel[0])} {_n(rel[1])}")
                    else:
                        cmds.append(f"l {_n(rel[0])} {_n(rel[1])}")
                    cur = nxt
                cmds.append("z")
                out.append(f'<path d="{" ".join(cmds)}"/>')
        out.append("</g></g></g>" if nested else "</g>")
    out += ["</g>", "</svg>"]
    return ("\n".join(out) + "\n").encode()


def _is_axis_rect(segs: list[Segment]) -> bool:
    return all(abs(s.a[0] - s.b[0]) < 1e-12 or abs(s.a[1] - s.b[1]) < 1e-12 for s in segs)


def _bezier_arc(s: Arc) -> list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]]:
    """An arc as cubic Béziers (≤ 90° each): (control 1, control 2, end)."""
    n = max(1, math.ceil(abs(s.sweep) / (math.pi / 2) - 1e-9))
    step = s.sweep / n
    k = 4 / 3 * math.tan(step / 4)
    out = []
    r = s.radius
    a0 = s.start_angle
    for i in range(n):
        t0, t1 = a0 + i * step, a0 + (i + 1) * step
        p0 = (s.c[0] + r * math.cos(t0), s.c[1] + r * math.sin(t0))
        p1 = (s.c[0] + r * math.cos(t1), s.c[1] + r * math.sin(t1))
        c1 = (p0[0] - k * r * math.sin(t0), p0[1] + k * r * math.cos(t0))
        c2 = (p1[0] + k * r * math.sin(t1), p1[1] - k * r * math.cos(t1))
        out.append((c1, c2, s.b if i == n - 1 else p1))
    return out


def pdf_bytes(d: Drawing, pages: int = 1, layer: str = "Cut") -> bytes:
    """A PDF whose page 1 draws every contour as a stroked path in mm (a `cm` scales mm to points), inside an
    optional content group named ``layer``; arcs as Béziers. Extra pages hold a single line."""
    from slotfit.geom import seg_bbox

    segs_all = [s for p in d.parts for c in p.contours for s in c.segs]
    _x0, _y0, x1, y1 = seg_bbox(segs_all)
    k = 72 / 25.4
    ops = [f"q {_n(k)} 0 0 {_n(k)} 0 0 cm 0.1 w 1 0 0 RG /OC /oc1 BDC"]
    for p in d.parts:
        for c in p.contours:
            ops.append(f"{_n(c.segs[0].a[0])} {_n(c.segs[0].a[1])} m")
            for s in c.segs:
                if isinstance(s, Arc):
                    for c1, c2, end in _bezier_arc(s):
                        ops.append(f"{_n(c1[0])} {_n(c1[1])} {_n(c2[0])} {_n(c2[1])} {_n(end[0])} {_n(end[1])} c")
                else:
                    ops.append(f"{_n(s.b[0])} {_n(s.b[1])} l")
            ops.append("h S")
    ops.append("EMC BT /F1 12 Tf 10 10 Td (label) Tj ET Q")
    contents = ["\n".join(ops)] + ["0 0 m 10 10 l S"] * (pages - 1)
    width, height = (x1 + 10) * k, (y1 + 10) * k
    objs: list[str] = []
    page_ids = [3 + 2 * i for i in range(pages)]
    ocg = 3 + 2 * pages
    objs.append(f"<< /Type /Catalog /Pages 2 0 R /OCProperties << /OCGs [{ocg} 0 R] /D << /Order [{ocg} 0 R] >> >> >>")
    objs.append(f"<< /Type /Pages /Kids [{' '.join(f'{i} 0 R' for i in page_ids)}] /Count {pages} >>")
    for i in range(pages):
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_n(width)} {_n(height)}] /Contents {page_ids[i] + 1} 0 R "
            f"/Resources << /Properties << /oc1 {ocg} 0 R >> "
            "/Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>"
        )
        body = contents[i]
        objs.append(f"<< /Length {len(body.encode())} >>\nstream\n{body}\nendstream")
    objs.append(f"<< /Type /OCG /Name ({layer}) >>")
    out = io.BytesIO()
    out.write(b"%PDF-1.5\n")
    offsets = []
    for n, body in enumerate(objs, start=1):
        offsets.append(out.tell())
        out.write(f"{n} 0 obj\n{body}\nendobj\n".encode())
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def lightburn_bytes(d: Drawing) -> bytes:
    """A LightBurn project: outlines as Paths (vertex and primitive lists), rectangular holes as Rects, circles as
    Ellipses, every part in a Group with a translating XForm."""
    from slotfit.geom import seg_bbox

    rows = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<LightBurnProject AppVersion="1.4.03" FormatVersion="1" MaterialHeight="0" MirrorX="False" MirrorY="False">',
        '  <CutSetting type="Cut"><index Value="0"/><name Value="C00"/></CutSetting>',
        '  <CutSetting type="Scan"><index Value="1"/><name Value="C01"/></CutSetting>',
    ]
    for p in d.parts:
        px0, py0, _, _ = p.bbox()
        rows.append(f'  <Shape Type="Group"><XForm>1 0 0 1 {_n(px0)} {_n(py0)}</XForm><Children>')
        for c in p.contours:
            segs = [s.translated((-px0, -py0)) for s in c.segs]
            if len(segs) == 2 and all(isinstance(s, Arc) for s in segs):
                arc = segs[0]
                assert isinstance(arc, Arc)
                r = arc.radius
                rows.append(
                    f'    <Shape Type="Ellipse" CutIndex="0" Rx="{_n(r)}" Ry="{_n(r)}">'
                    f"<XForm>1 0 0 1 {_n(arc.c[0])} {_n(arc.c[1])}</XForm></Shape>"
                )
            elif len(segs) == 4 and all(isinstance(s, Line) for s in segs) and _is_axis_rect(segs):
                bx0, by0, bx1, by1 = seg_bbox(segs)
                rows.append(
                    f'    <Shape Type="Rect" CutIndex="0" W="{_n(bx1 - bx0)}" H="{_n(by1 - by0)}" Cr="0">'
                    f"<XForm>1 0 0 1 {_n((bx0 + bx1) / 2)} {_n((by0 + by1) / 2)}</XForm></Shape>"
                )
            else:
                verts = "".join(f"V{_n(s.a[0])} {_n(s.a[1])}" for s in segs)
                prims = "".join(f"L{i} {(i + 1) % len(segs)}" for i in range(len(segs)))
                rows.append(
                    '    <Shape Type="Path" CutIndex="0"><XForm>1 0 0 1 0 0</XForm>'
                    f"<VertList>{verts}</VertList><PrimList>{prims}</PrimList></Shape>"
                )
        rows.append("  </Children></Shape>")
    rows.append('  <Shape Type="Rect" CutIndex="1" W="5" H="5" Cr="0"><XForm>1 0 0 1 -20 -20</XForm></Shape>')
    rows.append('  <Shape Type="Text" CutIndex="0" Str="hello"><XForm>1 0 0 1 0 0</XForm></Shape>')
    rows.append("</LightBurnProject>")
    return ("\n".join(rows) + "\n").encode()
