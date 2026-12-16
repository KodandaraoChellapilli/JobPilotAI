"""Document import/export without heavyweight dependencies: DOCX (zip+XML) and PDF writers, DOCX/PDF text readers,
and print-ready HTML templates. Output is deliberately plain and single-column so ATS parsers read it reliably."""
from __future__ import annotations

import html
import io
import re
import zipfile
from xml.etree import ElementTree as ET

TEMPLATES = {
    "classic": "Serif, traditional - safest for conservative employers.",
    "modern": "Clean sans-serif with an accent colour.",
    "compact": "Dense one-pager for long careers.",
}
_CSS = {
    "classic": "body{font:14px/1.5 Georgia,'Times New Roman',serif;color:#111;max-width:760px;margin:2em auto}h1{font-size:26px;margin:0}h2{font-size:15px;border-bottom:1px solid #444;text-transform:uppercase;letter-spacing:.05em;margin:18px 0 6px}",
    "modern": "body{font:14px/1.55 'Segoe UI',Arial,sans-serif;color:#1a1a1a;max-width:760px;margin:2em auto}h1{font-size:28px;margin:0;color:#1E3A8A}h2{font-size:13px;color:#1E3A8A;border-left:4px solid #10B981;padding-left:8px;text-transform:uppercase;letter-spacing:.08em;margin:18px 0 6px}",
    "compact": "body{font:12px/1.35 Arial,sans-serif;color:#111;max-width:780px;margin:1em auto}h1{font-size:20px;margin:0}h2{font-size:12px;border-bottom:1px solid #999;text-transform:uppercase;margin:10px 0 4px}li{margin:0}",
}


def render_html(text: str, template: str = "classic", content: dict | None = None) -> str:
    css = _CSS.get(template, _CSS["classic"])
    head = f"<html><head><meta charset=utf-8><title>Resume</title><style>{css}ul{{margin:4px 0 4px 18px;padding:0}}.meta{{color:#444}}@media print{{body{{margin:0}}}}</style></head><body>"
    if not content:
        return head + html.escape(text).replace("\n", "<br>") + "</body></html>"
    e = html.escape
    o = [f"<h1>{e(content.get('name') or 'Your Name')}</h1>", f"<div class=meta>{e(' | '.join(x for x in (content.get('email'), content.get('phone')) if x))}</div>"]
    if content.get("headline"):
        o.append(f"<div><b>{e(content['headline'])}</b></div>")
    if content.get("summary"):
        o += ["<h2>Summary</h2>", f"<p>{e(content['summary'])}</p>"]
    if content.get("skills"):
        o += ["<h2>Skills</h2>", f"<p>{e(', '.join(content['skills']))}</p>"]
    if content.get("experience"):
        o.append("<h2>Experience</h2>")
        for x in content["experience"]:
            o.append(f"<div><b>{e(x.get('title', ''))}</b>{' - ' + e(x['company']) if x.get('company') else ''} <span class=meta>({e(x.get('start', ''))} - {e(x.get('end', ''))})</span></div>")
            o.append("<ul>" + "".join(f"<li>{e(b)}</li>" for b in x.get("bullets", [])) + "</ul>")
    for key, title in (("projects", "Projects"), ("education", "Education"), ("certifications", "Certifications")):
        if content.get(key):
            o += [f"<h2>{title}</h2><ul>" + "".join(f"<li>{e(str(i))}</li>" for i in content[key]) + "</ul>"]
    return head + "".join(o) + "</body></html>"


def _lines(content: dict) -> list[tuple[str, str]]:
    """Resume as (kind, text) rows: name | meta | h | b(ullet) | p | job."""
    r = [("name", content.get("name") or "Your Name"), ("meta", " | ".join(x for x in (content.get("email"), content.get("phone")) if x))]
    if content.get("headline"):
        r.append(("p", content["headline"]))
    if content.get("summary"):
        r += [("h", "Summary"), ("p", content["summary"])]
    if content.get("skills"):
        r += [("h", "Skills"), ("p", ", ".join(content["skills"]))]
    if content.get("experience"):
        r.append(("h", "Experience"))
        for x in content["experience"]:
            r.append(("job", f"{x.get('title', '')}" + (f" - {x['company']}" if x.get("company") else "") + f" ({x.get('start', '')} - {x.get('end', '')})"))
            r += [("b", b) for b in x.get("bullets", [])]
    for key, title in (("projects", "Projects"), ("education", "Education"), ("certifications", "Certifications")):
        if content.get(key):
            r += [("h", title)] + [("b", str(i)) for i in content[key]]
    return r


# ----------------------------------------------------------------------------------------- DOCX
def _w(t: str, bold=False, size=None) -> str:
    rpr = ("<w:b/>" if bold else "") + (f'<w:sz w:val="{size}"/>' if size else "")
    return f'<w:p><w:r>{f"<w:rPr>{rpr}</w:rPr>" if rpr else ""}<w:t xml:space="preserve">{html.escape(t)}</w:t></w:r></w:p>'


def to_docx(content: dict) -> bytes:
    body = []
    for kind, t in _lines(content):
        body.append({"name": lambda t: _w(t, True, 36), "h": lambda t: _w(t.upper(), True, 24), "job": lambda t: _w(t, True),
                     "b": lambda t: _w("\u2022 " + t), "meta": lambda t: _w(t), "p": lambda t: _w(t)}[kind](t))
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    doc = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {ns}><w:body>{"".join(body)}<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1080" w:right="1080" w:bottom="1080" w:left="1080" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr></w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", doc)
    return buf.getvalue()


def docx_to_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            root = ET.fromstring(z.read("word/document.xml"))
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        raise ValueError("That file is not a valid .docx document.") from exc
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paras = []
    for p in root.iter(w + "p"):
        s = "".join("\t" if n.tag == w + "tab" else "\n" if n.tag == w + "br" else (n.text or "") for n in p.iter() if n.tag in (w + "t", w + "tab", w + "br"))
        paras.append(s.replace("\u2022 ", "- ", 1) if s.startswith("\u2022 ") else s)
    return "\n".join(paras).strip()


# ----------------------------------------------------------------------------------------- PDF
def _pdf_str(s: str) -> str:
    s = s.encode("cp1252", "replace").decode("cp1252")
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap(text: str, width: int) -> list[str]:
    out, line = [], ""
    for w in text.split():
        if len(line) + len(w) + 1 > width and line:
            out.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    return out + ([line] if line else [""])


def to_pdf(content: dict) -> bytes:
    """A real, selectable-text PDF (Helvetica, A4). Text-based so ATS and humans can both read it."""
    rows: list[tuple[str, float, str]] = []   # (font, size, text)
    for kind, t in _lines(content):
        if kind == "name":
            rows.append(("F2", 18, t))
        elif kind == "h":
            rows += [("", 0, ""), ("F2", 11, t.upper())]
        elif kind == "job":
            rows += [("F2", 10, x) for x in _wrap(t, 90)]
        elif kind == "b":
            wrapped = _wrap(t, 92)
            rows += [("F1", 10, ("-  " if i == 0 else "   ") + x) for i, x in enumerate(wrapped)]
        else:
            rows += [("F1", 10, x) for x in _wrap(t, 95)]
    pages, cur, y = [], [], 800.0
    for font, size, t in rows:
        lead = (size or 6) * 1.35
        if y - lead < 50:
            pages.append(cur)
            cur, y = [], 800.0
        y -= lead
        if t:
            cur.append(f"BT /{font} {size} Tf 50 {y:.1f} Td ({_pdf_str(t)}) Tj ET")
    pages.append(cur)
    objs: list[bytes] = [b"", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
                         b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"]
    kids = []
    for ops in pages:
        stream = "\n".join(ops).encode("cp1252", "replace")
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        cid = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {cid} 0 R /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>".encode())
        kids.append(f"{len(objs)} 0 R")
    objs[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()
    out = bytearray(b"%PDF-1.4\n")
    offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    return bytes(out)


def pdf_to_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError("PDF import needs the 'pypdf' package (pip install pypdf).") from exc
    try:
        text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
    except Exception as exc:
        raise ValueError("Could not read that PDF (it may be encrypted or corrupt).") from exc
    if not text.strip():
        raise ValueError("No selectable text found in that PDF (scanned image?). Paste the text instead.")
    return re.sub(r"[ \t]+\n", "\n", text).strip()


def extract_text(filename: str, data: bytes) -> str:
    n = filename.lower()
    if n.endswith(".pdf"):
        return pdf_to_text(data)
    if n.endswith(".docx"):
        return docx_to_text(data)
    if n.endswith((".txt", ".md")):
        return data.decode("utf-8", errors="replace")
    raise ValueError("Supported resume files: .pdf, .docx, .txt, .md")
