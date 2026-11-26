"""Hostile files (SPEC §13): each must be refused or imported with every removal counted, fetching nothing."""

from __future__ import annotations

import gzip
import io

BOX = '<rect x="10" y="10" width="50" height="30" stroke="#ff0000" fill="none"/>'
HEAD = (
    '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
    'width="100mm" height="100mm" viewBox="0 0 100 100">'
)

BILLION_LAUGHS = (
    '<?xml version="1.0"?>\n<!DOCTYPE svg [\n <!ENTITY lol "lol">\n'
    + "".join(f' <!ENTITY lol{i} "{("&lol" + (str(i - 1) if i > 1 else "") + ";") * 10}">\n' for i in range(1, 10))
    + "]>\n"
    + HEAD
    + "<text>&lol9;</text>"
    + BOX
    + "</svg>"
).encode()

EXTERNAL_ENTITY = (
    '<?xml version="1.0"?>\n<!DOCTYPE svg [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]>\n'
    + HEAD
    + "<text>&xxe;</text>"
    + BOX
    + "</svg>"
).encode()

EXTERNAL_IMAGE = (
    HEAD
    + '<image x="0" y="0" width="10" height="10" xlink:href="http://example.com/a.png"/>'
    + '<image x="0" y="0" width="10" height="10" href="file:///etc/passwd"/>'
    + BOX
    + "</svg>"
).encode()

EXTERNAL_USE = (
    HEAD + '<use href="http://example.com/sprite.svg#box"/><use xlink:href="file:///tmp/x.svg#a"/>' + BOX + "</svg>"
).encode()

CSS_URL = (
    HEAD
    + "<style>@import url(http://example.com/a.css); rect { fill: url(http://example.com/p.svg#g); }</style>"
    + '<rect x="70" y="70" width="5" height="5" style="stroke:#ff0000;fill:url(file:///etc/passwd)"/>'
    + BOX
    + "</svg>"
).encode()

SCRIPT = (HEAD + '<script>fetch("http://example.com")</script>' + BOX + "</svg>").encode()

FOREIGN_OBJECT = (
    HEAD
    + '<foreignObject width="10" height="10"><div xmlns="http://www.w3.org/1999/xhtml">x</div></foreignObject>'
    + BOX
    + "</svg>"
).encode()

EVENT_ATTRIBUTE = (
    HEAD
    + '<rect x="1" y="1" width="2" height="2" stroke="#ff0000" fill="none" onclick="alert(1)" onload="x()"/>'
    + BOX
    + "</svg>"
).encode()


def svgz_bomb(size: int = 101 * 1024 * 1024) -> bytes:
    """A small .svgz that unpacks to more than 100 MB."""
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9) as gz:
        gz.write((HEAD + "<desc>").encode())
        chunk = b" " * (1024 * 1024)
        for _ in range(size // len(chunk) + 1):
            gz.write(chunk)
        gz.write(b"</desc></svg>")
    return buf.getvalue()


def lightburn_bomb() -> bytes:
    entities = "".join(f'<!ENTITY a{i} "{("&a" + str(i - 1) + ";") * 10 if i else "aaaaaaaaaa"}">' for i in range(10))
    return (
        f'<?xml version="1.0"?><!DOCTYPE LightBurnProject [{entities}]>'
        '<LightBurnProject AppVersion="1.0" FormatVersion="1"><Notes>&a9;</Notes></LightBurnProject>'
    ).encode()


def dxf_with_xref() -> bytes:
    import ezdxf

    doc = ezdxf.new("R2010", units=4)
    doc.add_xref_def("http://example.com/other.dxf", "XR")
    msp = doc.modelspace()
    msp.add_blockref("XR", (0, 0))
    msp.add_lwpolyline([(0, 0), (50, 0), (50, 30), (0, 30)], close=True)
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode()
