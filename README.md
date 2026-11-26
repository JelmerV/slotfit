# slotfit

Re-fit downloaded flat-pack designs to the sheet you actually have.

slotfit opens a design for laser or CNC router — DXF, SVG, PDF, CorelDRAW, STEP and other common formats, even a
traced or hand-drawn one — cleans it up, finds the slots, mortises, tabs, finger
joints and captive nuts that depend on the material thickness, and lets you set your thickness, fit and machine —
with router corner reliefs that stay small and, where the joint allows, hidden. Four built-in templates make a box, a
tray, an egg-crate or a tab-and-slot box from a few fields.

> **Status:** under construction, milestone by milestone (see [docs/PROGRESS.md](docs/PROGRESS.md)). This README is
> replaced by the real one at the end of the build (SPEC §15, milestone 14).

## Documents

| | |
|---|---|
| [docs/SPEC.md](docs/SPEC.md) | the specification: behaviour, settings, architecture, milestones, definition of done |
| [docs/CHOICES.md](docs/CHOICES.md) | every design and configuration choice explained with a diagram |
| [docs/img/](docs/img/) | the diagrams |
| [docs/diagrams/make_diagrams.py](docs/diagrams/make_diagrams.py) | draws the diagrams from the spec's formulas (`python docs/diagrams/make_diagrams.py`, no dependencies) |
| [PROMPT.md](PROMPT.md) | the prompt that builds slotfit from this specification in one session |

![The slotfit pipeline](docs/img/pipeline.svg)

## Licence

MIT — see [LICENSE](LICENSE).
