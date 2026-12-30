"""Small Word files for the tests, written by hand so that a test can put anything in them."""

import io
import zipfile

NAMES = " ".join(
    f'xmlns:{short}="{name}"'
    for short, name in {
        "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
        "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
        "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    }.items()
)
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
STYLES = """
<w:style w:styleId="Title"><w:name w:val="Title"/></w:style>
<w:style w:styleId="H1"><w:name w:val="heading 1"/><w:pPr><w:outlineLvl w:val="0"/></w:pPr></w:style>
<w:style w:styleId="H2"><w:name w:val="heading 2"/><w:pPr><w:outlineLvl w:val="1"/></w:pPr></w:style>
<w:style w:styleId="Mine"><w:name w:val="My heading"/><w:basedOn w:val="H1"/></w:style>
<w:style w:styleId="TOC1"><w:name w:val="toc 1"/><w:basedOn w:val="H1"/></w:style>
"""


def p(text: str, style: str = "", about: str = "") -> str:
    """A paragraph. The text can also be XML."""
    run = text if text.startswith("<") else f"<w:r><w:t>{text}</w:t></w:r>"
    style = f'<w:pStyle w:val="{style}"/>' if style else ""
    return f"<w:p><w:pPr>{style}{about}</w:pPr>{run}</w:p>"


def table(*rows: list) -> str:
    """Each cell is its text, or (its text, its properties as XML)."""
    made = ""
    for row in rows:
        cells = [cell if isinstance(cell, tuple) else (cell, "") for cell in row]
        made += "<w:tr>"
        made += "".join(f"<w:tc><w:tcPr>{about}</w:tcPr>{p(text)}</w:tc>" for text, about in cells)
        made += "</w:tr>"
    return f"<w:tbl>{made}</w:tbl>"


def make_docx(*body: str, kind=WORD, pages=None, title="", **parts: str) -> bytes:
    """`parts` are other parts beside the text, such as footnotes="<w:footnote ...>"."""
    files = {
        "[Content_Types].xml": f'<Types><Override PartName="/word/document.xml" ContentType="{kind}"/></Types>',
        "word/document.xml": f"<w:document {NAMES}><w:body>{''.join(body)}</w:body></w:document>",
        "docProps/core.xml": f"<core><title>{title}</title></core>",
        "docProps/app.xml": f"<app><Pages>{pages}</Pages></app>",
    }
    for name, xml in {"styles": STYLES, **parts}.items():
        files[f"word/{name}.xml"] = f"<w:{name} {NAMES}>{xml}</w:{name}>"
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w", zipfile.ZIP_DEFLATED) as file:
        for name, xml in files.items():
            file.writestr(name, xml)
    return made.getvalue()
