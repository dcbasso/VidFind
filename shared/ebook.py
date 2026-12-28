# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Ebook (phase 3): prompts for the outline and the chapters, and export to HTML, EPUB and PDF.

The exporters receive an already assembled book (`title`, `author`, `language`, `template`, `cover`,
`chapters[{title, text, image}]`, `engines`), with images as PNG/JPEG/WebP bytes. No database or network.
"""

from __future__ import annotations

import base64
import html
import io
import json
import re
import uuid
import zipfile

from shared import creation, imagegen

FORMATS = ("pdf", "epub", "html", "audiobook")   # the audiobook comes out through the queue, not the export
MIME = {"pdf": "application/pdf", "epub": "application/epub+zip", "html": "text/html; charset=utf-8"}
LABELS = {   # fixed texts inside the book, in the content language
    "pt-BR": {"contents": "Sumário", "ai": "Texto e ilustrações criados com inteligência artificial.",
              "models": "Modelos de imagem"},
    "en": {"contents": "Contents", "ai": "Text and illustrations created with artificial intelligence.",
           "models": "Image models"},
    "es": {"contents": "Índice", "ai": "Texto e ilustraciones creados con inteligencia artificial.",
           "models": "Modelos de imagen"},
}


# ── Writing ──────────────────────────────────────────────────────────────────

def _context(project: dict, elements: list[dict]) -> str:
    d = project["data"]
    text = creation._brief(project, elements)
    if d["scenes"]:
        text += "\n\nScript already defined:\n" + "\n".join(
            f"{i}. {s['title']}: {s['action']}" for i, s in enumerate(d["scenes"], 1))
    return text


def outline_messages(project: dict, elements: list[dict], count: int, instruction: str = "") -> list[dict]:
    system = ('You are a writer. Plan a book from the plot. Answer ONLY with JSON in the format '
              '{"chapters":[{"title":"","summary":"","elements":["name"]}]}. "summary" says what happens in the chapter, '
              'in 2 or 3 sentences; "elements" uses only exact names from the records. Write titles and summaries in '
              'the language given in "Language of the text and dialogue".')
    ask = f"Plan {count} chapters." + (f" Additional request: {instruction}" if instruction else "")
    return [{"role": "system", "content": system},
            {"role": "user", "content": f"{_context(project, elements)}\n\n{ask}"}]


def parse_outline(text: str, elements: list[dict], count: int) -> list[dict]:
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        data = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        data = None
    items = data.get("chapters") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        raise creation.CreationError("no_chapters")
    by_name = {e["name"].strip().casefold(): e["id"] for e in elements}
    out = []
    for c in items[:count]:
        if not isinstance(c, dict) or not str(c.get("summary") or "").strip():
            raise creation.CreationError("chapter_without_summary")
        names = c.get("elements") if isinstance(c.get("elements"), list) else []
        out.append({"title": str(c.get("title") or "").strip()[:creation.MAX_NAME],
                    "summary": str(c["summary"]).strip()[:creation.MAX_FIELD], "text": "",
                    "elements": [by_name[str(n).strip().casefold()] for n in names
                                 if str(n).strip().casefold() in by_name]})
    return out


def chapter_messages(project: dict, elements: list[dict], index: int, words: int, instruction: str = "") -> list[dict]:
    chapters = project["data"]["book"]["chapters"]
    chapter = chapters[index]
    outline = "\n".join(f"{i}. {c['title']}: {c['summary']}" for i, c in enumerate(chapters, 1))
    ending = chapters[index - 1]["text"][-1200:] if index else ""
    system = ("You are a writer. Write the running text of ONE chapter, in the language given in \"Language of the "
              "text and dialogue\", consistent with the records, the plot and the previous chapters. No title, no "
              "markup, paragraphs separated by a blank line. After the text, a last line starting with \"SUMMARY:\" "
              "saying what was established in this chapter.")
    user = f"{_context(project, elements)}\n\nTable of contents:\n{outline}\n\n"
    if ending:
        user += f"End of the previous chapter:\n{ending}\n\n"
    user += f"Write chapter {index + 1} (\"{chapter['title']}\"), with about {words} words."
    user += f" Narrate ONLY this: {chapter['summary']}"
    if index + 1 < len(chapters):
        # without this the small model resolves the story already in the first chapter
        user += (f" Stop before what comes next and do not anticipate or resolve the next chapter "
                 f"({chapters[index + 1]['summary']})")
    if chapter["text"]:
        user += f"\n\nCurrent version, to be rewritten:\n{chapter['text'][:6000]}"
    if instruction:
        user += f"\nRequest: {instruction}"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def parse_chapter(text: str) -> tuple[str, str]:
    """(text, summary). The summary is optional: without it the outline's one still applies."""
    text = (text or "").strip()
    # on its own line (any case) or in uppercase stuck to the last paragraph
    marker = r"(?:\n[\s*#_]*(?i:resumo|sum{1,2}ary|resumen)|[\s*_]*\b(?:RESUMO|SUM{1,2}ARY|RESUMEN))[\s*_]*:"    # the model writes "SUMARY"
    parts = re.split(marker, "\n" + text)
    body, summary = (parts[0], parts[-1]) if len(parts) > 1 else (text, "")
    body = re.sub(r"^\s*(#+[^\n]*\n|\*\*[^\n]*\*\*\s*\n)", "", body.strip()).strip()
    if len(body) < 80:
        raise creation.CreationError("chapter_too_short")
    return body[:creation.MAX_CHAPTER_TEXT], summary.strip(" *_\n")[:creation.MAX_FIELD]


def illustration_prompt(project: dict, chapter: dict | None, references: list[dict], others: list[dict]) -> str:
    """Cover (`chapter=None`) or chapter illustration, in the same mold as the scene frames."""
    action = (f"{chapter['title']}. {chapter['summary']}" if chapter
              else f"Book cover illustration for \"{project['name']}\", no lettering. {project['data']['plot'][:600]}")
    scene = {"action": action, "title": "", "shot": "", "angle": "", "movement": ""}
    return imagegen.scene_prompt(project, scene, references, others, creation.KINDS)


# ── Export ───────────────────────────────────────────────────────────────────

def _clean(text: str) -> str:
    """Removes control characters that invalidate XML and PDF."""
    return re.sub(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", text or "")


def _esc(text: str) -> str:
    return html.escape(_clean(text), quote=True)


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", _clean(text)) if p.strip()]


def _colophon(book: dict) -> str:
    t = LABELS[book["language"]]
    models = f" {t['models']}: {', '.join(book['engines'])}." if book["engines"] else ""
    return t["ai"] + models


def _image_type(data: bytes) -> tuple[str, str]:
    ext = imagegen.image_kind(data[:16]) or "png"
    return ext, {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}[ext]


def _jpeg(data: bytes) -> bytes:
    """A 1024 px PNG weighs more than 1 MB; JPEG goes into the book."""
    from PIL import Image
    try:
        image = Image.open(io.BytesIO(data)).convert("RGB")
    except (OSError, ValueError):
        return data
    out = io.BytesIO()
    image.save(out, "JPEG", quality=88)
    return out.getvalue()


CSS = """body{font-family:Georgia,serif;line-height:1.6;max-width:40em;margin:0 auto;padding:1em}
h1,h2{line-height:1.25;text-align:center}img{display:block;max-width:100%;height:auto;margin:1em auto}
p{margin:0 0 .9em;text-align:justify}.author{text-align:center;font-style:italic}
.chapter{page-break-before:always}.novel img{max-width:55%}.colophon{font-size:.8em;margin-top:3em;text-align:center}"""


def to_html(book: dict) -> bytes:
    def img(data: bytes, alt: str) -> str:
        data = _jpeg(data)
        return f'<img src="data:{_image_type(data)[1]};base64,{base64.b64encode(data).decode()}" alt="{_esc(alt)}">'

    parts = [f'<!DOCTYPE html><html lang="{book["language"]}"><head><meta charset="utf-8">'
             f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{_esc(book["title"])}</title>'
             f'<style>{CSS}</style></head><body class="{book["template"]}"><h1>{_esc(book["title"])}</h1>']
    if book["author"]:
        parts.append(f'<p class="author">{_esc(book["author"])}</p>')
    if book["cover"]:
        parts.append(img(book["cover"], book["title"]))
    parts.append(f'<h2>{LABELS[book["language"]]["contents"]}</h2><ol>')
    parts += [f'<li><a href="#c{i}">{_esc(c["title"])}</a></li>' for i, c in enumerate(book["chapters"], 1)]
    parts.append("</ol>")
    for i, c in enumerate(book["chapters"], 1):
        parts.append(f'<section class="chapter" id="c{i}"><h2>{_esc(c["title"])}</h2>')
        if c["image"]:
            parts.append(img(c["image"], c["title"]))
        parts += [f"<p>{_esc(p)}</p>" for p in _paragraphs(c["text"])]
        parts.append("</section>")
    parts.append(f'<p class="colophon">{_esc(_colophon(book))}</p></body></html>')
    return "".join(parts).encode()


def to_epub(book: dict) -> bytes:
    lang, title = book["language"], _esc(book["title"])
    contents = LABELS[lang]["contents"]

    def page(name: str, body: str) -> str:
        return ('<?xml version="1.0" encoding="utf-8"?><!DOCTYPE html>'
                f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="{lang}" '
                f'xml:lang="{lang}"><head><title>{name}</title><link rel="stylesheet" href="style.css"/></head>'
                f'<body class="{book["template"]}">{body}</body></html>')

    files: dict[str, bytes] = {"style.css": CSS.encode()}
    manifest = ['<item id="css" href="style.css" media-type="text/css"/>',
                '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>']
    spine, toc = [], []

    def add_image(ident: str, data: bytes, props: str = "") -> str:
        data = _jpeg(data)
        ext, mime = _image_type(data)
        files[f"{ident}.{ext}"] = data
        manifest.append(f'<item id="{ident}" href="{ident}.{ext}" media-type="{mime}"{props}/>')
        return f"{ident}.{ext}"

    def add_page(ident: str, name: str, body: str) -> None:
        files[f"{ident}.xhtml"] = page(name, body).encode()
        manifest.append(f'<item id="{ident}" href="{ident}.xhtml" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="{ident}"/>')

    front = f"<h1>{title}</h1>"
    if book["author"]:
        front += f'<p class="author">{_esc(book["author"])}</p>'
    if book["cover"]:
        src = add_image("cover", book["cover"], ' properties="cover-image"')
        front += f'<img src="{src}" alt="{title}"/>'
    add_page("title", title, front)
    for i, c in enumerate(book["chapters"], 1):
        name = _esc(c["title"]) or str(i)
        body = f"<h2>{name}</h2>"
        if c["image"]:
            body += f'<img src="{add_image(f"img{i}", c["image"])}" alt="{name}"/>'
        body += "".join(f"<p>{_esc(p)}</p>" for p in _paragraphs(c["text"]))
        add_page(f"c{i}", name, body)
        toc.append(f'<li><a href="c{i}.xhtml">{name}</a></li>')
    add_page("colophon", title, f'<p class="colophon">{_esc(_colophon(book))}</p>')
    files["nav.xhtml"] = page(contents, f'<nav epub:type="toc"><h2>{contents}</h2><ol>{"".join(toc)}</ol></nav>').encode()

    ident = uuid.uuid5(uuid.NAMESPACE_URL, f"vidfind:{book['id']}")
    opf = ('<?xml version="1.0" encoding="utf-8"?>'
           '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
           f'<dc:identifier id="bookid">urn:uuid:{ident}</dc:identifier><dc:title>{title}</dc:title>'
           f'<dc:language>{lang}</dc:language>'
           + (f'<dc:creator>{_esc(book["author"])}</dc:creator>' if book["author"] else "")
           + f'<meta property="dcterms:modified">{book["modified"]}</meta></metadata>'
           f'<manifest>{"".join(manifest)}</manifest><spine>{"".join(spine)}</spine></package>')

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)   # must be the first one
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                   '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                   "</rootfiles></container>")
        z.writestr("OEBPS/content.opf", opf)
        for name, data in files.items():
            z.writestr(f"OEBPS/{name}", data)
    return out.getvalue()


def to_pdf(book: dict) -> bytes:
    """A5 page. The default PDF fonts cover Portuguese, English and Spanish."""
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer

    title = ParagraphStyle("t", fontName="Times-Bold", fontSize=22, leading=27, alignment=TA_CENTER, spaceAfter=10)
    head = ParagraphStyle("h", fontName="Times-Bold", fontSize=15, leading=19, alignment=TA_CENTER, spaceAfter=10)
    body = ParagraphStyle("b", fontName="Times-Roman", fontSize=11, leading=16, alignment=TA_JUSTIFY, spaceAfter=7)
    center = ParagraphStyle("c", parent=body, alignment=TA_CENTER, fontName="Times-Italic")
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A5, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=16 * mm,
                            bottomMargin=18 * mm, title=_clean(book["title"]), author=_clean(book["author"]))
    max_w = doc.width - 12

    def image(data: bytes, max_h: float):
        data = _jpeg(data)
        w, h = ImageReader(io.BytesIO(data)).getSize()
        scale = min(max_w / w, max_h / h)
        return Image(io.BytesIO(data), width=w * scale, height=h * scale)

    story = [Paragraph(_esc(book["title"]), title)]
    if book["author"]:
        story.append(Paragraph(_esc(book["author"]), center))
    if book["cover"]:
        story += [Spacer(1, 8), image(book["cover"], doc.height * 0.7)]
    story += [PageBreak(), Paragraph(LABELS[book["language"]]["contents"], head)]
    story += [Paragraph(f"{i}. {_esc(c['title'])}", body) for i, c in enumerate(book["chapters"], 1)]
    ratio = 0.55 if book["template"] == "illustrated" else 0.3
    for c in book["chapters"]:
        story += [PageBreak(), Paragraph(_esc(c["title"]), head)]
        if c["image"]:
            story += [image(c["image"], doc.height * ratio), Spacer(1, 10)]
        story += [Paragraph(_esc(p).replace("\n", "<br/>"), body) for p in _paragraphs(c["text"])]
    story += [Spacer(1, 30), Paragraph(_esc(_colophon(book)), center)]

    def number(canvas, document):
        canvas.setFont("Times-Roman", 9)
        canvas.drawCentredString(A5[0] / 2, 9 * mm, str(document.page))

    doc.build(story, onLaterPages=number)
    return out.getvalue()


EXPORTERS = {"pdf": to_pdf, "epub": to_epub, "html": to_html}
