"""STEP and IGES fixtures built with OpenCASCADE (SPEC §13 Formats): template parts extruded to bodies.

* every part of a ``tab_box`` (M3 fastening, so there are round holes) extruded to its thickness;
* the first wall gets a pocket from the top;
* the second wall gets two pockets from the top and one from the back (so the top stays the machined face);
* an extra chamfered body (not flat);
* all inside an assembly; the last part is placed through an assembly location (turned 90° and moved).
"""

from __future__ import annotations

import math
import tempfile
from dataclasses import dataclass
from pathlib import Path

from slotfit.geom import Arc, Contour
from slotfit.settings import Size, TabBoxSettings
from slotfit.templates import TEMPLATES
from slotfit.templates.build import TemplateResult

POCKET_DEPTH = 1.5  # [mm]
BACK_DEPTH = 1.0  # [mm]


@dataclass
class StepFixture:
    template: TemplateResult
    thickness: float
    step: bytes
    iges: bytes
    pocket_part: str  # template part name with a top pocket
    back_part: str  # template part name with two top pockets and a back pocket
    pockets: dict[str, list[tuple[float, float, float, float]]]  # part -> pocket rectangles in part coordinates


def _wire(c: Contour):  # type: ignore[no-untyped-def]
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.gp import gp_Pnt

    mw = BRepBuilderAPI_MakeWire()
    for s in c.segs:
        if isinstance(s, Arc):
            m = s.midpoint()
            arc = GC_MakeArcOfCircle(gp_Pnt(s.a[0], s.a[1], 0), gp_Pnt(m[0], m[1], 0), gp_Pnt(s.b[0], s.b[1], 0)).Value()
            mw.Add(BRepBuilderAPI_MakeEdge(arc).Edge())
        else:
            mw.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(s.a[0], s.a[1], 0), gp_Pnt(s.b[0], s.b[1], 0)).Edge())
    return mw.Wire()


def _solid(contours: list[Contour], t: float):  # type: ignore[no-untyped-def]
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Vec

    mf = BRepBuilderAPI_MakeFace(_wire(contours[0].oriented(True)), True)
    for h in contours[1:]:
        mf.Add(_wire(h.oriented(False)))
    return BRepPrimAPI_MakePrism(mf.Face(), gp_Vec(0, 0, t)).Shape()


def _cut_box(shape, x0: float, y0: float, x1: float, y1: float, z0: float, z1: float):  # type: ignore[no-untyped-def]
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    box = BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), gp_Pnt(x1, y1, z1)).Shape()
    return BRepAlgoAPI_Cut(shape, box).Shape()


def build() -> StepFixture:
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
    from OCP.GProp import GProp_GProps
    from OCP.IGESCAFControl import IGESCAFControl_Writer
    from OCP.Interface import Interface_Static
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    t = 3.0
    res = TEMPLATES.get("tab_box").generate(
        TabBoxSettings(size=Size.of("160x120x80"), thickness=t, fastening="M3", tabs_per_edge=2, finger_count=5)
    )
    doc = TDocStd_Document(TCollection_ExtendedString("fixture"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    asm = tool.NewShape()
    TDataStd_Name.Set_s(asm, TCollection_ExtendedString("box assembly"))
    names = [res.names[p.label] for p in res.drawing.parts]
    pocket_part, back_part = names[1], names[2]
    pockets: dict[str, list[tuple[float, float, float, float]]] = {}
    for idx, part in enumerate(res.drawing.parts):
        name = res.names[part.label]
        x0, y0, x1, y1 = part.bbox()
        local = [c.translated((-x0, -y0)) for c in part.contours]
        shape = _solid(local, t)
        w, h = x1 - x0, y1 - y0
        if name == pocket_part:
            r = (w * 0.3, h * 0.4, w * 0.45, h * 0.6)
            shape = _cut_box(shape, *r, t - POCKET_DEPTH, t + 1)
            pockets[name] = [r]
        if name == back_part:
            r1, r2, rb = (
                (w * 0.2, h * 0.4, w * 0.3, h * 0.6),
                (w * 0.4, h * 0.4, w * 0.5, h * 0.6),
                (w * 0.65, h * 0.4, w * 0.75, h * 0.6),
            )
            shape = _cut_box(shape, *r1, t - POCKET_DEPTH, t + 1)
            shape = _cut_box(shape, *r2, t - POCKET_DEPTH, t + 1)
            shape = _cut_box(shape, *rb, -1, BACK_DEPTH)
            pockets[name] = [r1, r2, rb]
        label = tool.AddShape(shape, False)
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(name))
        trsf = gp_Trsf()
        if idx == len(res.drawing.parts) - 1:  # placed through the assembly: turned 90° about Z, moved
            trsf.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), math.pi / 2)
            move = gp_Trsf()
            move.SetTranslation(gp_Vec(500, 300, 40))
            trsf = move.Multiplied(trsf)
        else:
            trsf.SetTranslation(gp_Vec(0, 200 * idx, 0))
        tool.AddComponent(asm, label, TopLoc_Location(trsf))
    chamfered = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), gp_Pnt(50, 30, t)).Shape()
    mk = BRepFilletAPI_MakeChamfer(chamfered)
    exp = TopExp_Explorer(chamfered, TopAbs_EDGE)
    while exp.More():  # chamfer an edge of the top face (a vertical edge would only cut a corner in 2D)
        edge = TopoDS.Edge(exp.Current())
        props = GProp_GProps()
        BRepGProp.LinearProperties_s(edge, props)
        if abs(props.CentreOfMass().Z() - t) < 1e-9:
            break
        exp.Next()
    mk.Add(1.0, edge)
    clabel = tool.AddShape(mk.Shape(), False)
    TDataStd_Name.Set_s(clabel, TCollection_ExtendedString("chamfered"))
    move = gp_Trsf()
    move.SetTranslation(gp_Vec(-200, 0, 0))
    tool.AddComponent(asm, clabel, TopLoc_Location(move))
    tool.UpdateAssemblies()
    with tempfile.TemporaryDirectory() as tmp:
        step_path = Path(tmp) / "box.step"
        w1 = STEPCAFControl_Writer()
        w1.Transfer(doc, STEPControl_AsIs)
        w1.Write(str(step_path))
        iges_path = Path(tmp) / "box.igs"
        Interface_Static.SetIVal_s("write.iges.brep.mode", 1)  # solids as BRep entities, not loose faces
        w2 = IGESCAFControl_Writer()
        w2.Transfer(doc)
        w2.Write(str(iges_path))
        return StepFixture(res, t, step_path.read_bytes(), iges_path.read_bytes(), pocket_part, back_part, pockets)
