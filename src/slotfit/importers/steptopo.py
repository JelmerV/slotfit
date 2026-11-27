"""The STEP/IGES topology pass (SPEC §4.1.5): the only code that imports OpenCASCADE (OCP).

It reads the file once and turns each solid into a plain body record (faces with surface type, normal or axis, plane
offset, area and loops of lines, arcs and flattened curves), returned as JSON-able dicts. It always runs in a worker
process; the main process never imports this module's dependencies.
"""

from __future__ import annotations

import contextlib
import os
import tempfile
from collections.abc import Callable, Iterator
from typing import Any

ProgressFn = Callable[[str], None]
SEW_TOLERANCE = 1e-3  # [mm] loose faces closer than this are sewn into one shell


def topology_pass(data: bytes, suffix: str, curve_tolerance: float, progress: Any = None) -> list[dict[str, Any]]:
    """Read STEP or IGES bytes into body records. ``progress`` is an optional queue receiving progress strings."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Cylinder, GeomAbs_Line, GeomAbs_Plane, GeomAbs_SurfaceOfExtrusion
    from OCP.GProp import GProp_GProps
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.IGESCAFControl import IGESCAFControl_Reader
    from OCP.OCP.collections import Sequence_TDF_Label
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED, TopAbs_SHELL, TopAbs_SOLID, TopAbs_WIRE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool

    def report(text: str) -> None:
        if progress is not None:
            progress.put(text)

    def label_name(label: Any) -> str:
        attr = TDataStd_Name()
        if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
            return str(attr.Get().ToExtString())
        return ""

    with tempfile.TemporaryDirectory(prefix="slotfit-step-") as tmp, _quiet():
        path = os.path.join(tmp, "input" + suffix)
        with open(path, "wb") as fh:
            fh.write(data)
        doc = TDocStd_Document(TCollection_ExtendedString("slotfit"))
        reader: Any = STEPCAFControl_Reader() if suffix in (".step", ".stp") else IGESCAFControl_Reader()
        reader.SetNameMode(True)
        if reader.ReadFile(path) != IFSelect_RetDone:
            raise ValueError("OpenCASCADE could not read the file")
        if not reader.Transfer(doc):
            raise ValueError("OpenCASCADE could not transfer the file's shapes")
    tool: Any = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())

    solids: list[tuple[str, Any]] = []

    def visit(label: Any, location: Any, inherited: str) -> None:
        name = label_name(label) or inherited
        if XCAFDoc_ShapeTool.IsReference_s(label):
            ref = type(label)()
            XCAFDoc_ShapeTool.GetReferredShape_s(label, ref)
            loc = location.Multiplied(XCAFDoc_ShapeTool.GetLocation_s(label))
            visit(ref, loc, label_name(label) or name)
            return
        if XCAFDoc_ShapeTool.IsAssembly_s(label):
            comps = Sequence_TDF_Label()
            XCAFDoc_ShapeTool.GetComponents_s(label, comps, False)
            for i in range(1, comps.Length() + 1):
                visit(comps.Value(i), location, name)
            return
        shape = XCAFDoc_ShapeTool.GetShape_s(label).Moved(location)
        found = []
        for kind in (TopAbs_SOLID, TopAbs_SHELL):  # IGES often carries closed shells instead of solids
            exp = TopExp_Explorer(shape, kind)
            while exp.More():
                found.append(exp.Current())
                exp.Next()
            if found:
                break
        if not found:  # only loose (trimmed) faces, as IGES files often have: sew them into shells
            sew = BRepBuilderAPI_Sewing(SEW_TOLERANCE)
            exp = TopExp_Explorer(shape, TopAbs_FACE)
            n_faces = 0
            while exp.More():
                sew.Add(exp.Current())
                n_faces += 1
                exp.Next()
            if n_faces:
                sew.Perform()
                exp = TopExp_Explorer(sew.SewedShape(), TopAbs_SHELL)
                while exp.More():
                    found.append(exp.Current())
                    exp.Next()
        for k, solid in enumerate(found):
            solids.append((name if len(found) == 1 else f"{name} {k + 1}".strip(), solid))

    free = Sequence_TDF_Label()
    tool.GetFreeShapes(free)
    for i in range(1, free.Length() + 1):
        visit(free.Value(i), TopLoc_Location(), "")

    def pnt(p: Any) -> list[float]:
        return [p.X(), p.Y(), p.Z()]

    def edge_record(edge: Any, face: Any) -> dict[str, Any]:
        curve = BRepAdaptor_Curve(edge)
        reversed_ = edge.Orientation() == TopAbs_REVERSED
        u0, u1 = curve.FirstParameter(), curve.LastParameter()
        p0, p1 = curve.Value(u0), curve.Value(u1)
        if reversed_:
            p0, p1 = p1, p0
        kind = curve.GetType()
        if kind == GeomAbs_Line:
            return {"kind": "line", "points": [pnt(p0), pnt(p1)]}
        if kind == GeomAbs_Circle:
            circ = curve.Circle()
            axis = circ.Axis().Direction()
            normal = [axis.X(), axis.Y(), axis.Z()]
            if reversed_:
                normal = [-v for v in normal]
            mid = curve.Value((u0 + u1) / 2)
            return {
                "kind": "circle",
                "points": [pnt(p0), pnt(p1)],
                "centre": pnt(circ.Location()),
                "radius": circ.Radius(),
                "normal": normal,  # the arc runs counter-clockwise about this axis
                "mid": pnt(mid),
            }
        sampler = GCPnts_QuasiUniformDeflection(curve, curve_tolerance)
        pts = [pnt(sampler.Value(i)) for i in range(1, sampler.NbPoints() + 1)] if sampler.IsDone() else [pnt(p0), pnt(p1)]
        if reversed_:
            pts.reverse()
        return {"kind": "poly", "points": pts}

    bodies: list[dict[str, Any]] = []
    for n, (name, solid) in enumerate(solids, start=1):
        report(f"reading {'STEP' if suffix in ('.step', '.stp') else 'IGES'}: body {n} of {len(solids)}")
        faces: list[dict[str, Any]] = []
        fexp = TopExp_Explorer(solid, TopAbs_FACE)
        while fexp.More():
            face = TopoDS.Face(fexp.Current())
            fexp.Next()
            surf = BRepAdaptor_Surface(face)
            stype = surf.GetType()
            rec: dict[str, Any] = {"type": "other", "normal": [0.0, 0.0, 0.0], "axis": [0.0, 0.0, 0.0], "offset": 0.0}
            flip = face.Orientation() == TopAbs_REVERSED
            if stype == GeomAbs_Plane:
                pln = surf.Plane()
                d = pln.Axis().Direction()
                normal = [d.X(), d.Y(), d.Z()]
                if not pln.Direct():
                    normal = [-v for v in normal]
                if flip:
                    normal = [-v for v in normal]
                loc = pln.Location()
                rec.update(type="plane", normal=normal, offset=normal[0] * loc.X() + normal[1] * loc.Y() + normal[2] * loc.Z())
            elif stype == GeomAbs_Cylinder:
                d = surf.Cylinder().Axis().Direction()
                rec.update(type="cylinder", axis=[d.X(), d.Y(), d.Z()])
            elif stype == GeomAbs_SurfaceOfExtrusion:
                d = surf.Direction()
                rec.update(type="extrusion", axis=[d.X(), d.Y(), d.Z()])
            props = GProp_GProps()
            BRepGProp.SurfaceProperties_s(face, props)
            rec["area"] = props.Mass()
            outer = BRepTools.OuterWire_s(face)
            loops = []
            wexp = TopExp_Explorer(face, TopAbs_WIRE)
            while wexp.More():
                wire = TopoDS.Wire(wexp.Current())
                wexp.Next()
                edges = []
                we = BRepTools_WireExplorer(wire, face)
                while we.More():
                    edge = we.Current()
                    if not BRep_Tool.Degenerated_s(edge):
                        edges.append(edge_record(edge, face))
                    we.Next()
                loops.append({"outer": wire.IsSame(outer), "edges": edges})
            rec["loops"] = loops
            faces.append(rec)
        bodies.append({"name": name or f"Body {n}", "faces": faces})
    return bodies


@contextlib.contextmanager
def _quiet() -> Iterator[None]:
    """OpenCASCADE's readers print to standard output; keep the worker's output clean."""
    saved = os.dup(1)
    devnull = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(devnull, 1)
        yield
    finally:
        os.dup2(saved, 1)
        os.close(devnull)
        os.close(saved)


def ocp_version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("cadquery-ocp")
    except PackageNotFoundError:
        return ""
