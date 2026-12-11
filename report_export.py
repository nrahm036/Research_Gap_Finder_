"""Report generation: turn a finished, checked run into a report the user can download (PDF or Word).

Python only, no LLM: the report can only contain what the agents produced and Python checked, so it
cannot add an unverified claim. It is built only when the user asks for it on the page (human approval).
It is laid out like an academic paper: title, abstract, numbered sections, citations and references.
Read top to bottom: the content of the report -> the paper layout -> Word file -> PDF file.
"""
# %% 1. Imports
import io
import os
import re
from datetime import datetime
from xml.sax.saxutils import escape

GAP_TYPES = {"conflict_between_papers": "Papers disagree", "inferred_across_papers": "Weakness the papers share",
             "stated_by_authors": "Stated by the authors"}
COVERAGE = {"addressed": "addressed by the papers", "partially_addressed": "partly addressed by the papers",
            "unaddressed": "not addressed by the papers"}
STRENGTH = {"high": 0, "medium": 1, "low": 2}
CHECK_ORDER = {"still_open": 0, "possibly_addressed": 1}


# %% 2. The content of the report, in reading order (shared by the Word and PDF versions)
def report_content(run):
    """Everything the report says, as plain Python data. `run` is a saved run from the page."""
    report, verdict = run.get("gap_report"), run.get("verification")
    if not report:
        raise ValueError("This run has no gap report, so there is nothing to put in a report.")
    papers = {p["paper_id"]: p for p in run.get("papers", [])}
    checks = {c["gap_number"]: c for c in (verdict or {}).get("gap_checks", [])}

    if verdict is None:
        status = ("Not verified", "The References & Verification agent did not finish checking this report. Treat every gap as unverified.")
    elif verdict["verdict"] == "accept":
        status = ("Quotes verified", "Every quote was found word for word in its paper, and every gap was searched for in other "
                                     "papers. Whether each gap matters is the agents' judgment: read the quotes before citing them.")
    else:
        status = ("Not fully verified", "Some quotes could not be found in their papers. Check the marked quotes "
                                        "before relying on this report.")

    gaps = []
    for number, gap in enumerate(report["gaps"], start=1):
        check = checks.get(number) or {"status": "not_checked"}
        gaps.append({"number": number, "gap": gap, "check": check})
    gaps.sort(key=lambda g: (CHECK_ORDER.get(g["check"]["status"], 2), STRENGTH.get(g["gap"]["confidence"], 3)))
    still_open = sum(g["check"]["status"] == "still_open" for g in gaps)
    wrong = {(q["paper_id"], q["quote"]) for q in (verdict or {}).get("unverified_quotes", [])}

    return {
        "question": run.get("question", ""),
        "date": run.get("saved_at") or datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": status,
        "summary": (f"{len(gaps)} gap{'s' if len(gaps) != 1 else ''} found in {len(papers)} "
                    f"paper{'s' if len(papers) != 1 else ''}; the question is "
                    f"{COVERAGE.get(report['coverage'], report['coverage'])}. {still_open} of {len(gaps)} gaps are "
                    f"still open after a wider search of arXiv and Semantic Scholar."),
        "gaps": gaps,
        "papers": papers,
        "trail": {p["paper_id"]: p for p in report.get("papers", [])},  # what each paper covers
        "wrong_quotes": wrong,
        "missing": report.get("missing_data", []),
        "flags": report.get("security_flags", []),
        "references": (verdict or {}).get("references", []),
    }


def check_text(check):
    if check["status"] == "still_open":
        return f"Still open: none of the {check.get('papers_checked', 0)} most relevant other papers seems to solve it."
    if check["status"] == "possibly_addressed":
        return "Possibly addressed: " + (check.get("reason") or "another paper may solve it.")
    return "Not checked."


def reference_text(paper, references):
    """The reference Agent 3's tool built for this paper, or the same format from the arXiv record."""
    for line in references:
        if f"). {paper['title']}. " in line:
            return line
    authors = ", ".join(paper.get("authors", [])[:3]) or "Unknown author"
    link = f"https://doi.org/{paper['doi']}" if paper.get("doi") else paper.get("link", "")
    return f"{authors} ({paper.get('year') or 'n.d.'}). {paper['title']}. arXiv. {link}"


FOOTER = ("Built by Python from the agents' checked results; no AI wrote this report. Research Gap Finder, "
          "INSE 691 group project.")
METHOD = (
    "Papers were retrieved from arXiv by a search agent. A second agent compared them and listed the research "
    "gaps, supporting each with quotations. A third agent checked the quotations against the paper text and "
    "searched arXiv and Semantic Scholar, where available, for other work that may already address each gap.")
SCOPE = ("Only a small set of papers was compared and only the top search results were read for each gap, so a gap "
         "marked as still open may have been addressed by work that these searches did not return.")


# %% 3. The paper layout, as a list of blocks that both file types draw
# A block is (kind, value). A paragraph is a list of (text, style) pieces: "" plain, "b" bold, "i" italic,
# "ok" or "warn" bold and coloured.
def paper_blocks(c):
    numbers = {pid: n for n, pid in enumerate(c["papers"], start=1)}  # P7 -> [3], the order of the references

    def cite(pid):
        return f"[{numbers[pid]}]" if pid in numbers else f"[{pid}]"

    def cited(value):  # the agents' own sentences say "P7"; the reader needs the reference number
        return re.sub(r"\bP\d+\b", lambda m: cite(m[0]) if m[0] in numbers else m[0], value)

    status_style = "ok" if c["status"][0] == "Quotes verified" else "warn"
    blocks = [
        ("kicker", "Research gap report"),
        ("title", c["question"]),
        ("byline", f"Research Gap Finder  \u00b7  {c['date']}"),
        ("abstract_heading", "Abstract"),
        ("abstract", [(f"This report examines the question \u201c{c['question']}\u201d. {c['summary']}", "")]),
        ("abstract", [(c["status"][0] + ". ", status_style), (c["status"][1], "")]),
        ("h1", "1. Method"),
        ("para", [(METHOD, "")]),
        ("h1", "2. Papers reviewed"),
    ]
    if c["papers"]:
        rows = [["Ref.", "Paper", "Year", "Text read", "Publication"]]
        for pid, paper in c["papers"].items():
            rows.append([cite(pid), paper["title"], str(paper.get("year") or "n.d."),
                         "Full text" if paper.get("availability") == "full_text" else "Abstract only",
                         "Published (DOI)" if paper.get("published") else "Preprint"])
        blocks += [("caption", "Table 1. Papers compared. Preprints may not be peer-reviewed."), ("table", rows)]
        for pid in c["papers"]:
            covered = c["trail"].get(pid, {}).get("covered_part")
            if covered:
                blocks.append(("para", [(f"{cite(pid)} ", "b"), (cited(covered), "")]))
    else:
        blocks.append(("para", [("None.", "")]))

    blocks.append(("h1", "3. Research gaps"))
    blocks.append(("para", [("Gaps that are still open are listed first, then by the confidence of the analysis.", "")]))
    for i, item in enumerate(c["gaps"], start=1):
        gap = item["gap"]
        blocks.append(("h2", f"3.{i} {GAP_TYPES.get(gap['type'], gap['type'])}"))
        blocks.append(("para", [(f"Gap {i}. ", "b"), (cited(gap["description"]), "")]))
        blocks.append(("para", [("Confidence: ", "i"), (f"{gap['confidence']}.", "")]))
        blocks.append(("label", [("Evidence:", "i")]))
        for ev in gap["evidence"]:
            pieces = [(f"\u201c{ev['quote']}\u201d {cite(ev['paper_id'])}", "")]
            if (ev["paper_id"], ev["quote"]) in c["wrong_quotes"]:
                pieces += [(" ", ""), ("Not found in this paper.", "warn")]
            blocks.append(("quote", pieces))
        blocks.append(("para", [("Wider search: ", "i"), (cited(check_text(item["check"])), "")]))
        for other in item["check"].get("may_address", []):
            blocks.append(("bullet", f"{other['title']} ({other.get('year') or 'n.d.'}). {other.get('link', '')}"))

    blocks += [("h1", "4. Limitations"), ("para", [(SCOPE, "")])]
    for title, items in (("4.1 Missing data", c["missing"]), ("4.2 Security flags", c["flags"])):
        blocks.append(("h2", title))
        blocks += [("bullet", cited(line)) for line in items] or [("para", [("None.", "")])]

    blocks.append(("h1", "References"))
    for pid, paper in c["papers"].items():
        blocks.append(("reference", (cite(pid), reference_text(paper, c["references"]))))
    blocks.append(("note", FOOTER))
    return blocks


# %% 4. Word (.docx): easy to edit later
def to_docx(run):
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    c = report_content(run)
    doc = Document()
    black, grey = RGBColor(0, 0, 0), RGBColor(0x55, 0x55, 0x55)
    colours = {"ok": RGBColor(0x1F, 0x6B, 0x3A), "warn": RGBColor(0x9A, 0x4D, 0x00)}
    for name, size in (("Normal", 11), ("Heading 1", 13), ("Heading 2", 11), ("List Bullet", 11)):
        style = doc.styles[name]
        style.font.name = "Times New Roman"
        style.font.size = Pt(size)
        fonts = style.element.get_or_add_rPr().get_or_add_rFonts()
        for key in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):  # or the theme font wins
            fonts.attrib.pop(qn(key), None)
        if name.startswith("Heading"):
            style.font.color.rgb = black
            style.paragraph_format.space_before = Pt(14 if name == "Heading 1" else 10)
            style.paragraph_format.space_after = Pt(6)
    doc.styles["Normal"].paragraph_format.space_after = Pt(6)
    section = doc.sections[0]
    section.left_margin = section.right_margin = section.top_margin = section.bottom_margin = Inches(1)

    page_number = section.footer.paragraphs[0]
    page_number.alignment = WD_ALIGN_PARAGRAPH.CENTER
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    page_number._p.append(field)

    def add(pieces, size=None, align=WD_ALIGN_PARAGRAPH.JUSTIFY, indent=0.0, colour=None, style=None):
        p = doc.add_paragraph(style=style)
        p.alignment = align
        if indent:
            p.paragraph_format.left_indent = p.paragraph_format.right_indent = Inches(indent)
        for value, look in pieces:
            r = p.add_run(value)
            r.bold = look in ("b", "ok", "warn")
            r.italic = look == "i"
            if size:
                r.font.size = Pt(size)
            if look in colours:
                r.font.color.rgb = colours[look]
            elif colour is not None:
                r.font.color.rgb = colour
        return p

    center, left = WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.LEFT
    for kind, value in paper_blocks(c):
        if kind == "kicker":
            add([(value, "")], size=10, align=center, colour=grey)
        elif kind == "title":
            add([(value, "b")], size=17, align=center)
        elif kind == "byline":
            add([(value, "")], size=10, align=center, colour=grey)
        elif kind == "abstract_heading":
            add([(value, "b")], align=center)
        elif kind == "abstract":
            add(value, size=10, indent=0.5)
        elif kind in ("h1", "h2"):
            doc.add_heading(value, level=int(kind[1]))
        elif kind == "para":
            add(value)
        elif kind == "label":
            add(value).paragraph_format.keep_with_next = True
        elif kind == "quote":
            add(value, size=10, indent=0.4)
        elif kind == "bullet":
            add([(value, "")], align=left, style="List Bullet")
        elif kind == "caption":
            add([(value, "i")], size=9.5, align=left)
        elif kind == "table":
            table = doc.add_table(rows=len(value), cols=len(value[0]))
            table.style = "Table Grid"
            table.alignment = WD_TABLE_ALIGNMENT.CENTER
            table.autofit = False
            for r, row in enumerate(value):
                for col, (cell_text, width) in enumerate(zip(row, (0.5, 3.1, 0.6, 1.1, 1.2))):
                    cell = table.cell(r, col)
                    cell.width = Inches(width)
                    cell.text = cell_text
                    for run_ in cell.paragraphs[0].runs:
                        run_.font.size = Pt(9.5)
                        run_.bold = r == 0
            doc.add_paragraph()
        elif kind == "reference":
            p = add([(f"{value[0]}\t{value[1]}", "")], size=10, align=left)
            p.paragraph_format.left_indent = Inches(0.4)
            p.paragraph_format.first_line_indent = Inches(-0.4)
            p.paragraph_format.tab_stops.add_tab_stop(Inches(0.4))
        elif kind == "note":
            add([(value, "i")], size=9, align=left, colour=grey)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


# %% 5. PDF: ready to share or print
FONT_CANDIDATES = [  # a serif font with accents, curly quotes and symbols: regular, bold, italic
    ("/System/Library/Fonts/Supplemental/Times New Roman.ttf", "/System/Library/Fonts/Supplemental/Times New Roman Bold.ttf",
     "/System/Library/Fonts/Supplemental/Times New Roman Italic.ttf"),
    ("C:/Windows/Fonts/times.ttf", "C:/Windows/Fonts/timesbd.ttf", "C:/Windows/Fonts/timesi.ttf"),
    ("/mnt/c/Windows/Fonts/times.ttf", "/mnt/c/Windows/Fonts/timesbd.ttf", "/mnt/c/Windows/Fonts/timesi.ttf"),
    ("/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
     "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
     "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf"),
]


def pdf_fonts():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    names = ("ReportSerif", "ReportSerif-Bold", "ReportSerif-Italic")
    for files in FONT_CANDIDATES:
        if all(os.path.exists(f) for f in files):
            try:
                for name, file in zip(names, files):
                    pdfmetrics.registerFont(TTFont(name, file))
                return (*names, False)
            except Exception:
                continue
    return "Times-Roman", "Times-Bold", "Times-Italic", True  # basic font: limited to Latin characters


def to_pdf(run):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    c = report_content(run)
    regular, bold, italic, basic = pdf_fonts()

    def text(value):
        value = str(value)
        if basic:  # the basic font cannot draw other characters
            value = (value.replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'")
                     .replace("\u2013", "-").replace("\u2014", "-").encode("latin-1", "replace").decode("latin-1"))
        return escape(value)

    def rich(pieces):
        out = ""
        for value, look in pieces:
            if look == "i":
                out += f'<font name="{italic}">{text(value)}</font>'
            elif look:
                colour = {"ok": ' color="#1F6B3A"', "warn": ' color="#9A4D00"'}.get(look, "")
                out += f'<font name="{bold}"{colour}>{text(value)}</font>'
            else:
                out += text(value)
        return out

    def style(name, font=regular, size=11, **more):
        return ParagraphStyle(name, fontName=font, fontSize=size, leading=size * 1.35, **more)

    grey = colors.HexColor("#555555")
    s = {
        "kicker": style("kicker", size=10, alignment=TA_CENTER, textColor=grey, spaceAfter=8),
        "title": style("title", bold, 17, alignment=TA_CENTER, spaceAfter=8),
        "byline": style("byline", size=10, alignment=TA_CENTER, textColor=grey, spaceAfter=18),
        "abstract_heading": style("ah", bold, 11, alignment=TA_CENTER, spaceAfter=5),
        "abstract": style("abstract", size=10, alignment=TA_JUSTIFY, leftIndent=36, rightIndent=36, spaceAfter=5),
        "h1": style("h1", bold, 13, spaceBefore=14, spaceAfter=6, keepWithNext=True),
        "h2": style("h2", bold, 11, spaceBefore=9, spaceAfter=4, keepWithNext=True),
        "para": style("para", alignment=TA_JUSTIFY, spaceAfter=6),
        "label": style("label", spaceAfter=4, keepWithNext=True),
        "quote": style("quote", size=10, alignment=TA_JUSTIFY, leftIndent=28, rightIndent=28, spaceAfter=6),
        "bullet": style("bullet", size=10.5, leftIndent=24, bulletIndent=10, spaceAfter=3),
        "caption": style("caption", italic, 9.5, spaceAfter=5, keepWithNext=True),
        "cell": style("cell", size=9),
        "head": style("head", bold, 9),
        "reference": style("reference", size=10, leftIndent=28, bulletIndent=0, spaceAfter=4),
        "note": style("note", italic, 9, textColor=grey, spaceBefore=18),
    }
    story = []
    for kind, value in paper_blocks(c):
        if kind in ("abstract", "para", "label", "quote"):
            story.append(Paragraph(rich(value), s[kind]))
        elif kind == "bullet":
            story.append(Paragraph(text(value), s[kind], bulletText="-" if basic else "\u2022"))
        elif kind == "reference":
            story.append(Paragraph(text(value[1]), s[kind], bulletText=text(value[0])))
        elif kind == "table":
            cells = [[Paragraph(text(v), s["head" if r == 0 else "cell"]) for v in row] for r, row in enumerate(value)]
            table = Table(cells, colWidths=[w * inch for w in (0.45, 3.2, 0.5, 1.1, 1.25)], repeatRows=1)
            table.setStyle(TableStyle([  # horizontal rules only, as in journal tables
                ("LINEABOVE", (0, 0), (-1, 0), 1, colors.black), ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.black),
                ("LINEBELOW", (0, -1), (-1, -1), 1, colors.black), ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]))
            story += [table, Spacer(1, 10)]
        else:
            story.append(Paragraph(text(value), s[kind]))

    def page_number(canvas, doc):
        canvas.setFont(regular, 9)
        canvas.drawCentredString(letter[0] / 2, 0.55 * inch, str(doc.page))

    buffer = io.BytesIO()
    SimpleDocTemplate(buffer, pagesize=letter, leftMargin=inch, rightMargin=inch, topMargin=0.9 * inch,
                      bottomMargin=0.9 * inch, title="Research gap report", author="Research Gap Finder"
                      ).build(story, onFirstPage=page_number, onLaterPages=page_number)
    return buffer.getvalue()
