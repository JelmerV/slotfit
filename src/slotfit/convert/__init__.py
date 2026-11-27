"""External converters (SPEC §4.1.6): the only code that runs other programs.

Registered through the ``slotfit.importers`` entry point like any plugin; the core never imports this package. It
imports no geometry module and no NiceGUI: it turns bytes into bytes (SVG, PDF or DXF) that a built-in importer reads.
"""
