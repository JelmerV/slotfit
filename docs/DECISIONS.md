# Decisions

One line per decision the specification left open (SPEC: "the builder decides, keeps it simple, and logs it").
Newest at the bottom; the milestone that made it in brackets.

- [M1] Async GUI and forms tests use the anyio pytest plugin (anyio ships with NiceGUI) and NiceGUI's `user_simulation`; no pytest-asyncio.
- [M1] `Size` (the `200x150x100` short form) has fields `length`, `width`, `height`; it is one text field in forms.
- [M1] `tab_box` gets an Advanced `finger_count` (0 = auto) for its corner finger joints, because the template oracle (§13) needs explicit finger counts and §11.4 had none for it.
- [M1] Third-party plugin settings models are shown in Advanced with their defaults and are not stored in the project file in v1 (no dict fields allowed, and no plugin needs it yet).
- [M1] Project files write `hardware` and `manual` list items in full (not only non-default fields), so each item stays readable.
- [M1] Visible (non-Advanced) group fields are `target`, `fit`, `depth_anchor`; `name`, `design`, `design_gap` are shown in step ② as text, not as form fields.
