"""Report generation: turn a finished, checked run into a report the user can download (PDF or Word).

Python only, no LLM: the report can only contain what the agents produced and Python checked, so it
cannot add an unverified claim. It is built only when the user asks for it on the page (human approval).
Read top to bottom: the content of the report -> Word file -> PDF file.
"""
# %% 1. Imports
import io
import os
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


def paper_line(paper):
    if not paper:
        return ""
    authors = ", ".join(paper.get("authors", [])[:3])
    kind = "published (DOI)" if paper.get("published") else "preprint, may not be peer-reviewed"
    return f"{paper['title']} ({paper.get('year') or 'n.d.'}). {authors}. {kind}. {paper.get('link', '')}"


FOOTER = ("Built by Python from the agents' checked results; no AI wrote this report. Research Gap Finder, "
          "INSE 691 group project.")


# %% 3. Word (.docx): easy to edit later
def to_docx(run):
    from docx import Document
    from docx.shared import Inches, Pt, RGBColor

    c = report_content(run)
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)
    doc.add_heading("Research gap report", level=0)
    doc.add_paragraph().add_run(c["question"]).italic = True
    meta = doc.add_paragraph(f"Created {c['date']}")
    meta.runs[0].font.color.rgb = RGBColor(0x5A, 0x64, 0x78)

    label = doc.add_paragraph()
    status = label.add_run(c["status"][0] + ". ")
    status.bold = True
    status.font.color.rgb = RGBColor(0x2E, 0x7D, 0x4F) if c["status"][0] == "Quotes verified" else RGBColor(0xB2, 0x5B, 0x00)
    label.add_run(c["status"][1])
    doc.add_paragraph(c["summary"])

    doc.add_heading("The gaps", level=1)
    for i, item in enumerate(c["gaps"], start=1):
        gap = item["gap"]
        doc.add_heading(f"Gap {i}. {gap['description']}", level=2)
        doc.add_paragraph(f"{GAP_TYPES.get(gap['type'], gap['type'])}, {gap['confidence']} confidence.")
        for ev in gap["evidence"]:
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.35)
            p.add_run(f"\u201c{ev['quote']}\u201d").italic = True
            paper = c["papers"].get(ev["paper_id"])
            source = p.add_run(f"\n{ev['paper_id']}: {paper['title'] if paper else ''}")
            source.font.size = Pt(9.5)
            source.font.color.rgb = RGBColor(0x5A, 0x64, 0x78)
            if (ev["paper_id"], ev["quote"]) in c["wrong_quotes"]:
                p.add_run("\nNot found in this paper.").bold = True
        doc.add_paragraph(check_text(item["check"]))
        for other in item["check"].get("may_address", []):
            doc.add_paragraph(f"{other['title']} ({other.get('year') or 'n.d.'}). {other.get('link', '')}", style="List Bullet")

    doc.add_heading("The papers", level=1)
    for pid, paper in c["papers"].items():
        doc.add_paragraph(f"{pid}. {paper_line(paper)}", style="List Bullet")
    for title, items in (("Missing data", c["missing"]), ("Security flags", c["flags"]), ("References", c["references"])):
        doc.add_heading(title, level=1)
        for line in items or ["None."]:
            doc.add_paragraph(line, style="List Bullet")
    foot = doc.add_paragraph(FOOTER)
    foot.runs[0].font.size = Pt(9)
    foot.runs[0].font.color.rgb = RGBColor(0x5A, 0x64, 0x78)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


# %% 4. PDF: ready to share or print
FONT_CANDIDATES = [  # a font with accents, curly quotes and symbols; the first one found is used
    ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    ("/Library/Fonts/Arial.ttf", "/Library/Fonts/Arial Bold.ttf"),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
]


def pdf_fonts():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    for regular, bold in FONT_CANDIDATES:
        if os.path.exists(regular) and os.path.exists(bold):
            try:
                pdfmetrics.registerFont(TTFont("ReportSans", regular))
                pdfmetrics.registerFont(TTFont("ReportSans-Bold", bold))
                return "ReportSans", "ReportSans-Bold", False
            except Exception:
                continue
    return "Helvetica", "Helvetica-Bold", True  # basic font: limited to Latin characters


def to_pdf(run):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    c = report_content(run)
    regular, bold, basic = pdf_fonts()

    def text(value):
        value = escape(str(value))
        if basic:  # the basic font cannot draw other characters
            value = (value.replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'")
                     .replace("\u2013", "-").replace("\u2014", "-").encode("latin-1", "replace").decode("latin-1"))
        return value

    ink, muted = colors.HexColor("#1B2A4A"), colors.HexColor("#5A6478")
    s = {
        "title": ParagraphStyle("t", fontName=bold, fontSize=22, leading=26, textColor=ink, spaceAfter=8),
        "q": ParagraphStyle("q", fontName=regular, fontSize=12, leading=16, textColor=ink, spaceAfter=4),
        "meta": ParagraphStyle("m", fontName=regular, fontSize=9, leading=12, textColor=muted, spaceAfter=10),
        "h1": ParagraphStyle("h1", fontName=bold, fontSize=15, leading=19, textColor=ink, spaceBefore=14, spaceAfter=6),
        "h2": ParagraphStyle("h2", fontName=bold, fontSize=11.5, leading=15, textColor=ink, spaceBefore=10, spaceAfter=3),
        "body": ParagraphStyle("b", fontName=regular, fontSize=10.5, leading=14.5, textColor=ink, spaceAfter=5),
        "quote": ParagraphStyle("qu", fontName=regular, fontSize=10, leading=14, textColor=ink, leftIndent=14,
                                borderPadding=(2, 0, 2, 8), borderColor=colors.HexColor("#C98A00"),
                                borderWidth=0, spaceAfter=5),
        "bullet": ParagraphStyle("li", fontName=regular, fontSize=10, leading=13.5, textColor=ink, leftIndent=12,
                                 bulletIndent=2, spaceAfter=3),
        "foot": ParagraphStyle("f", fontName=regular, fontSize=8.5, leading=11, textColor=muted, spaceBefore=18),
    }
    status_color = "#2E7D4F" if c["status"][0] == "Quotes verified" else "#B25B00"
    story = [Paragraph("Research gap report", s["title"]), Paragraph(text(c["question"]), s["q"]),
             Paragraph(f"Created {text(c['date'])}", s["meta"]),
             Paragraph(f'<font name="{bold}" color="{status_color}">{text(c["status"][0])}.</font> {text(c["status"][1])}', s["body"]),
             Paragraph(text(c["summary"]), s["body"]), Paragraph("The gaps", s["h1"])]
    for i, item in enumerate(c["gaps"], start=1):
        gap = item["gap"]
        story.append(Paragraph(f"Gap {i}. {text(gap['description'])}", s["h2"]))
        story.append(Paragraph(f"{text(GAP_TYPES.get(gap['type'], gap['type']))}, {text(gap['confidence'])} confidence.", s["meta"]))
        for ev in gap["evidence"]:
            paper = c["papers"].get(ev["paper_id"])
            wrong = (ev["paper_id"], ev["quote"]) in c["wrong_quotes"]
            note = f' <font name="{bold}" color="#B25B00">Not found in this paper.</font>' if wrong else ""
            story.append(Paragraph(f"\u201c{text(ev['quote'])}\u201d<br/><font color='#5A6478'>{text(ev['paper_id'])}: "
                                   f"{text(paper['title'] if paper else '')}</font>{note}", s["quote"]))
        story.append(Paragraph(text(check_text(item["check"])), s["body"]))
        for other in item["check"].get("may_address", []):
            story.append(Paragraph(f"{text(other['title'])} ({text(other.get('year') or 'n.d.')}). {text(other.get('link', ''))}",
                                   s["bullet"], bulletText="\u2022" if not basic else "-"))
    story.append(Paragraph("The papers", s["h1"]))
    for pid, paper in c["papers"].items():
        story.append(Paragraph(f"{text(pid)}. {text(paper_line(paper))}", s["bullet"], bulletText="\u2022" if not basic else "-"))
    for title, items in (("Missing data", c["missing"]), ("Security flags", c["flags"]), ("References", c["references"])):
        story.append(Paragraph(title, s["h1"]))
        for line in items or ["None."]:
            story.append(Paragraph(text(line), s["bullet"], bulletText="\u2022" if not basic else "-"))
    story.append(Spacer(1, 6))
    story.append(Paragraph(text(FOOTER), s["foot"]))

    buffer = io.BytesIO()
    SimpleDocTemplate(buffer, pagesize=letter, leftMargin=inch, rightMargin=inch, topMargin=0.9 * inch,
                      bottomMargin=0.9 * inch, title="Research gap report", author="Research Gap Finder").build(story)
    return buffer.getvalue()
