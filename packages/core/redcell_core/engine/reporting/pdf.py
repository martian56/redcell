"""Render the PDF report with ReportLab: cover, TOC, executive summary,
methodology, findings, attack surface, recommendations."""

from __future__ import annotations

import base64
import re
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    HRFlowable,
    Image,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.tableofcontents import TableOfContents

from ..planning.settings import PLACEHOLDERS
from .footholds import left_summary, where_left
from .text import humanize

INK = colors.HexColor("#14181f")
MUTED = colors.HexColor("#5b6675")
ACCENT = colors.HexColor("#c8102e")
RULE = colors.HexColor("#d8dee7")
PANEL = colors.HexColor("#f4f6f9")

SEV = {
    "critical": colors.HexColor("#b3123a"),
    "high": colors.HexColor("#e05a1a"),
    "medium": colors.HexColor("#c99700"),
    "low": colors.HexColor("#2f77c9"),
    "info": colors.HexColor("#5b6675"),
}
COVER_TARGETS = 5
MAX_REVIEWED_FILES = 200
_CODE_EVIDENCE = re.compile(
    r"(?m)(?:^\s*\d+\s*[:|\t]\s*\S"
    r"|^\S+:\d+:\s*\S"
    r"|^(?: {2,}|\t)\S"
    r"|;\s*$|[{}]"
    r"|^\s*[\w.\[\]-]+=\S"
    r"|=>|==|!=|:=|(?<!:)//|/\*|\s=\s"
    r"|\bSELECT\b.+\bFROM\b"
    r"|^\s*(?:GET|POST|PUT|PATCH|DELETE)\s+/|HTTP/\d\.\d)"
)


def _looks_like_code(text: str) -> bool:
    return bool(_CODE_EVIDENCE.search(text or ""))


SEV_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
_STATUS_LABELS = {
    "candidate": "Candidate",
    "verified": "Verified",
    "inconclusive": "Inconclusive",
    "fixed": "Fixed",
    "accepted_risk": "Accepted Risk",
    "dismissed": "Dismissed",
}


def _status_label(status: str | None, kind: str = "") -> str:
    raw = (status or "").strip()
    if not raw:
        return "-"
    if raw == "verified" and kind == "code":
        return "Confirmed in Code"
    return _STATUS_LABELS.get(raw, raw.replace("_", " ").title())


def _status_style(st: dict, status: str | None):
    raw = (status or "").strip()
    if raw in ("verified", "fixed", "accepted_risk", "dismissed"):
        return st[raw]
    return st["small"]


_FONTS_DIR = Path(__file__).resolve().parent / "fonts"
_FONT_SANS = "DejaVuSans"
_FONT_SANS_BOLD = "DejaVuSans-Bold"
_FONT_MONO = "DejaVuSansMono"
_FONT_FILES = (
    (_FONT_SANS, "DejaVuSans.ttf"),
    (_FONT_SANS_BOLD, "DejaVuSans-Bold.ttf"),
    (_FONT_MONO, "DejaVuSansMono.ttf"),
)


def _register_fonts() -> None:
    registered = set(pdfmetrics.getRegisteredFontNames())
    for name, filename in _FONT_FILES:
        if name not in registered:
            pdfmetrics.registerFont(TTFont(name, str(_FONTS_DIR / filename)))
    pdfmetrics.registerFontFamily(_FONT_SANS, normal=_FONT_SANS, bold=_FONT_SANS_BOLD)


def _styles():
    _register_fonts()
    ss = getSampleStyleSheet()
    st = {
        "title": ParagraphStyle("rc_title", parent=ss["Title"], fontName=_FONT_SANS_BOLD,
                                fontSize=30, leading=34, textColor=INK, alignment=TA_LEFT),
        "subtitle": ParagraphStyle("rc_sub", fontName=_FONT_SANS, fontSize=13, leading=18,
                                   textColor=MUTED),
        "h1": ParagraphStyle("H1", fontName=_FONT_SANS_BOLD, fontSize=16, leading=20,
                             textColor=INK, spaceBefore=6, spaceAfter=8),
        "h2": ParagraphStyle("H2", fontName=_FONT_SANS_BOLD, fontSize=12.5, leading=16,
                             textColor=INK, spaceBefore=12, spaceAfter=4),
        "body": ParagraphStyle("rc_body", fontName=_FONT_SANS, fontSize=10, leading=15,
                               textColor=INK, spaceAfter=6),
        "small": ParagraphStyle("rc_small", fontName=_FONT_SANS, fontSize=8.5, leading=12,
                                textColor=MUTED),
        "verified": ParagraphStyle("rc_verified", fontName=_FONT_SANS_BOLD, fontSize=8.5,
                                   leading=12, textColor=colors.HexColor("#1a7f4b")),
        "fixed": ParagraphStyle("rc_fixed", fontName=_FONT_SANS_BOLD, fontSize=8.5,
                                leading=12, textColor=colors.HexColor("#2f6f9f")),
        "accepted_risk": ParagraphStyle("rc_accepted_risk", fontName=_FONT_SANS_BOLD, fontSize=8.5,
                                        leading=12, textColor=colors.HexColor("#8a5a00")),
        "dismissed": ParagraphStyle("rc_dismissed", fontName=_FONT_SANS, fontSize=8.5,
                                    leading=12, textColor=MUTED),
        "meta": ParagraphStyle("rc_meta", fontName=_FONT_SANS, fontSize=9, leading=13, textColor=INK),
        "mono": ParagraphStyle("rc_mono", fontName=_FONT_MONO, fontSize=8, leading=11, textColor=INK),
        "evidence": ParagraphStyle("rc_evidence", fontName=_FONT_MONO, fontSize=8, leading=11, textColor=INK,
                                   backColor=PANEL, borderColor=RULE, borderWidth=0.4,
                                   borderPadding=(6, 8, 6, 8), leftIndent=8, rightIndent=8,
                                   spaceBefore=8, spaceAfter=10),
        "label": ParagraphStyle("rc_label", fontName=_FONT_SANS_BOLD, fontSize=8, leading=11,
                                textColor=MUTED),
        "coverlabel": ParagraphStyle("rc_cl", fontName=_FONT_SANS_BOLD, fontSize=9, leading=12,
                                     textColor=MUTED),
        "covervalue": ParagraphStyle("rc_cv", fontName=_FONT_SANS, fontSize=11, leading=15, textColor=INK),
    }
    return st


def _p(text, style):
    return Paragraph(escape(humanize(str(text or ""))).replace("\n", "<br/>"), style)


def _verbatim(text, style):
    body = escape(str(text or "")).replace("\r\n", "\n").replace("\t", "    ")
    body = re.sub(r"^ +| {2,}", lambda m: "&nbsp;" * len(m.group()), body, flags=re.M)
    return Paragraph(body.replace("\n", "<br/>"), style)


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n[truncated, {len(text) - limit} more characters]"


def _evidence_text(request: str | None, response: str | None, limit: int = 1600) -> str:
    request, response = request or "", response or ""
    parts = [_clip(request, max(limit // 2, limit - len(response))), _clip(response, max(limit // 2, limit - len(request)))]
    return "\n\n".join(p for p in parts if p)


def _finding_text(text, style, edited: bool):
    if not edited:
        return _p(text, style)
    return Paragraph(escape(str(text or "")).replace("\n", "<br/>"), style)


class _Bar(Flowable):
    """A thin colored severity chip used inline in tables."""
    def __init__(self, label, color, width=26 * mm, height=5 * mm):
        super().__init__()
        self.label, self.color, self.width, self.height = label, color, width, height

    def draw(self):
        c = self.canv
        c.setFillColor(self.color)
        c.roundRect(0, 0, self.width, self.height, 1.5, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont(_FONT_SANS_BOLD, 7.5)
        c.drawCentredString(self.width / 2, self.height / 2 - 2.6, self.label.upper())


class _Doc(BaseDocTemplate):
    def __init__(self, buf, *, company, classification, report_id, **kw):
        super().__init__(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                         topMargin=24 * mm, bottomMargin=20 * mm, **kw)
        self.company = company
        self.classification = classification
        self.report_id = report_id
        frame = Frame(self.leftMargin, self.bottomMargin,
                      self.width, self.height, id="body")
        cover = Frame(self.leftMargin, self.bottomMargin, self.width, self.height, id="cover")
        self.addPageTemplates([
            PageTemplate(id="cover", frames=[cover]),
            PageTemplate(id="content", frames=[frame], onPage=self._decorate),
        ])

    def _decorate(self, canvas, doc):
        canvas.saveState()
        w, h = A4
        canvas.setFont(_FONT_SANS_BOLD, 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(20 * mm, h - 14 * mm, self.company.upper())
        canvas.drawRightString(w - 20 * mm, h - 14 * mm, self.classification.upper())
        canvas.setStrokeColor(RULE)
        canvas.setLineWidth(0.5)
        canvas.line(20 * mm, h - 16 * mm, w - 20 * mm, h - 16 * mm)
        canvas.line(20 * mm, 15 * mm, w - 20 * mm, 15 * mm)
        canvas.setFont(_FONT_SANS, 7.5)
        canvas.drawString(20 * mm, 11 * mm, self.classification.upper())
        canvas.drawCentredString(w / 2, 11 * mm, self.report_id)
        canvas.drawRightString(w - 20 * mm, 11 * mm, f"Page {doc.page - 1}")
        canvas.restoreState()

    def afterFlowable(self, flowable):
        if isinstance(flowable, Paragraph):
            name = flowable.style.name
            # Footer numbering excludes the cover (Page = doc.page - 1); match it
            # in the TOC so the listed page numbers line up with the footers.
            page = max(1, self.page - 1)
            if name == "H1":
                self.notify("TOCEntry", (0, flowable.getPlainText(), page))
            elif name == "H2":
                self.notify("TOCEntry", (1, escape(flowable.getPlainText()), page))


REPORT_SUBTITLES = {
    "network": "Penetration Test Report",
    "general": "Security Assessment Report",
    "code": "Source Code Security Review",
    "mobile": "Mobile Application Security Assessment",
    "osint": "OSINT Intelligence Report",
}


# A4 less the two 20 mm margins and the 6 pt padding on each side of the frame.
COVER_TEXT_WIDTH = A4[0] - 40 * mm - 12


def _cover(st, ctx) -> list:
    out: list = []
    out.append(Spacer(1, 6 * mm))
    logo = _logo_image(ctx.get("logo_data_url"), max_w=COVER_TEXT_WIDTH, max_h=22 * mm)
    if logo is not None:
        out.append(logo)
        out.append(Spacer(1, 10 * mm))
    else:
        out.append(_p(ctx["company"], ParagraphStyle("cc", fontName=_FONT_SANS_BOLD, fontSize=16,
                                                     textColor=ACCENT)))
        out.append(Spacer(1, 8 * mm))
    out.append(HRFlowable(width="100%", thickness=2, color=ACCENT, spaceAfter=14))
    out.append(_p(ctx["title"], st["title"]))
    out.append(Spacer(1, 3 * mm))
    out.append(_p(REPORT_SUBTITLES.get(ctx.get("kind", ""), REPORT_SUBTITLES["network"]), st["subtitle"]))
    out.append(Spacer(1, 16 * mm))
    client = (ctx["session"].client or "").strip()
    targets = ctx["session"].targets or []
    shown_targets = ", ".join(targets[:COVER_TARGETS])
    if len(targets) > COVER_TARGETS:
        shown_targets += f" and {len(targets) - COVER_TARGETS} more"
    rows = [
        *([("Client", client)] if client and client.lower() not in PLACEHOLDERS else []),
        ("Engagement", ctx["session"].name),
        ("Targets", shown_targets or "unset"),
        ("Report ID", ctx["report_id"]),
        ("Date", _utc_date(ctx["generated_at"])),
        ("Classification", ctx["classification"]),
    ]
    if ctx.get("contact"):
        rows.append(("Prepared by", ctx["contact"]))
    data = [[_p(k, st["coverlabel"]), _p(v, st["covervalue"])] for k, v in rows]
    t = Table(data, colWidths=[38 * mm, None])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, RULE),
    ]))
    out.append(t)
    out.append(Spacer(1, 20 * mm))
    out.append(HRFlowable(width="100%", thickness=0.5, color=RULE, spaceAfter=6))
    out.append(_p("This document contains confidential information intended only for the named "
                  "recipient. Handle and distribute according to its classification.", st["small"]))
    return out


def _logo_image(data_url, max_w, max_h):
    if not data_url or "," not in data_url:
        return None
    try:
        raw = base64.b64decode(data_url.split(",", 1)[1])
        img = Image(BytesIO(raw))
        scale = min(max_w / max(1, img.imageWidth), max_h / max(1, img.imageHeight))
        img.drawWidth = img.imageWidth * scale
        img.drawHeight = img.imageHeight * scale
        img.hAlign = "LEFT"
        return img
    except Exception:
        return None


def _sev_summary_table(st, findings) -> Table:
    counts = {s: sum(1 for f in findings if f.severity == s) for s in SEV}
    header = [_p("Severity", st["label"]), _p("Count", st["label"])]
    rows = [header]
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), PANEL),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    for s in ["critical", "high", "medium", "low", "info"]:
        rows.append([_Bar(s, SEV[s]), _p(str(counts[s]), st["meta"])])
    t = Table(rows, colWidths=[40 * mm, None])
    t.setStyle(TableStyle(style))
    return t


def _utc_date(generated_at: str) -> str:
    return f"{generated_at[:10]} {generated_at[11:16]} UTC" if len(generated_at) > 15 else f"{generated_at[:10]} UTC"


def _findings_index(st, findings, kind: str = "", operator_fields=None) -> Table:
    header = [_p("ID", st["label"]), _p("Finding", st["label"]),
              _p("Severity", st["label"]), _p("CVSS", st["label"]), _p("Status", st["label"])]
    rows = [header]
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), PANEL),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    for f in findings:
        rows.append([
            _p(f.id, st["small"]),
            _finding_text(f.title, st["meta"], "title" in (operator_fields or {}).get(f.id, ())),
            _Bar(f.severity, SEV.get(f.severity, MUTED), width=22 * mm),
            _p(f"{f.cvss:.1f}" if f.cvss else "-", st["meta"]),
            _p(_status_label(f.status, kind), _status_style(st, f.status)),
        ])
    status_w = 28 * mm if kind == "code" else 24 * mm
    t = Table(rows, colWidths=[41 * mm, None, 26 * mm, 14 * mm, status_w], repeatRows=1)
    t.setStyle(TableStyle(style))
    return t


MAX_IMAGE_PIXELS = 40_000_000


def _evidence_image(raw: bytes, max_w: float, max_h: float):
    try:
        reader = ImageReader(BytesIO(raw))
        w, h = reader.getSize()
        if w < 1 or h < 1 or w * h > MAX_IMAGE_PIXELS:
            return None
        reader.getRGBData()
        scale = min(max_w / w, max_h / h, 1.0)
        img = Image(BytesIO(raw), width=w * scale, height=h * scale)
        img.hAlign = "LEFT"
        return img
    except Exception:
        return None


def _finding_detail(st, f, narrative, evidence_entries=None, images=None, kind: str = "",
                    operator_fields=None) -> list:
    edited = (operator_fields or {}).get(f.id, ())
    nf = (narrative.get("findings") or {}).get(f.id, {})
    vector = getattr(f, "cvss_vector", None)
    references = list(getattr(f, "references", None) or [])
    blank = _p("", st["meta"])
    meta = [
        [_p("Severity", st["label"]), _Bar(f.severity, SEV.get(f.severity, MUTED), width=24 * mm),
         _p("CVSS", st["label"]), _p(f"{f.cvss:.1f}" if f.cvss else "-", st["meta"])],
    ]
    spans = []
    if vector:
        spans.append(len(meta))
        meta.append([_p("CVSS Vector", st["label"]), _verbatim(vector, st["mono"]), blank, blank])
    meta.append([_p("CWE", st["label"]), _p(f.cwe or "-", st["meta"]),
                 _p("Status", st["label"]), _p(_status_label(f.status, kind), _status_style(st, f.status))])
    retest_status = getattr(f, "retest_status", None)
    if retest_status:
        retest_label = _status_label(retest_status)
        if f.status == "fixed" and retest_status == "reproducible":
            retest_label = "Reproducible (conflicts with Fixed status)"
        spans.append(len(meta))
        meta.append([_p("Retest", st["label"]), _p(retest_label, st["meta"]), blank, blank])
    spans.append(len(meta))
    meta.append([_p("Location", st["label"]), _verbatim(f.location or "-", st["meta"]), blank, blank])
    mt = Table(meta, colWidths=[22 * mm, None, 18 * mm, 26 * mm])
    mt.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        *[("SPAN", (1, r), (3, r)) for r in spans],
    ]))
    block: list = [
        _finding_text(f.title, st["h2"], "title" in edited),
        mt,
        Spacer(1, 3),
    ]
    description = (getattr(f, "description", None) or "").strip()
    if description:
        block.append(_p("Description", st["label"]))
        block.append(_finding_text(description, st["body"], "description" in edited))
    block.extend([
        _p("Impact", st["label"]),
        _p(nf.get("impact") or "-", st["body"]),
    ])
    ev = _evidence_text(f.evidence_request, f.evidence_response)
    if ev.strip():
        block.append(_p("Evidence", st["label"]))
        if kind == "code" and not _looks_like_code(ev):
            block.append(_verbatim(ev, st["body"]))
        else:
            block.append(_verbatim(ev, st["evidence"]))
    if evidence_entries:
        for pe in evidence_entries[:5]:
            block.append(_verbatim(f"Captured Traffic: {pe.method} {pe.url}", st["label"]))
            parts = []
            if pe.request_headers:
                parts.append(f"Request Headers:\n{_clip(pe.request_headers, 600)}")
            if pe.request_body:
                parts.append(f"Request Body:\n{_clip(pe.request_body, 600)}")
            if pe.response_headers:
                parts.append(f"Response Headers:\n{_clip(pe.response_headers, 600)}")
            if pe.response_body:
                parts.append(f"Response Body:\n{_clip(pe.response_body, 600)}")
            if parts:
                block.append(_verbatim("\n\n".join(parts), st["evidence"]))
    shots = []
    for name, raw in (images or [])[:3]:
        img = _evidence_image(raw, max_w=150 * mm, max_h=95 * mm)
        if img is not None:
            shots.append((name, img))
    if shots:
        block.append(_p("Screenshots", st["label"]))
        for name, img in shots:
            block.append(img)
            block.append(_p(name, st["small"]))
            block.append(Spacer(1, 4))
    block.append(_p("Remediation", st["label"]))
    remediation = f.remediation if "remediation" in edited else nf.get("remediation") or f.remediation
    block.append(_finding_text(remediation or "-", st["body"], "remediation" in edited))
    if references:
        block.append(_p("References", st["label"]))
        for ref in references:
            block.append(_verbatim(ref, st["small"]))
    block.append(HRFlowable(width="100%", thickness=0.4, color=RULE, spaceBefore=8, spaceAfter=8))
    return block


MAX_HOST_PORTS = 20
MAX_PORT_LINE = 45


def _ports_text(ports) -> str:
    lines = []
    for p in ports or []:
        if isinstance(p, dict):
            line = " ".join(str(v) for v in (p.get("port"), p.get("service")) if v not in (None, ""))
            line = f"{line} ({p['version']})" if p.get("version") else line
        else:
            line = str(p)
        line = " ".join(line.split())
        lines.append(line if len(line) <= MAX_PORT_LINE else f"{line[:MAX_PORT_LINE - 3].rstrip()}...")
    if len(lines) > MAX_HOST_PORTS:
        lines[MAX_HOST_PORTS:] = [f"and {len(lines) - MAX_HOST_PORTS} more"]
    return "\n".join(lines) or "-"


def build_pdf(ctx: dict) -> bytes:
    st = _styles()
    findings = sorted(ctx["findings"], key=lambda f: (SEV_ORDER.get(f.severity, 9), -(f.cvss or 0)))
    narrative = ctx["narrative"]
    buf = BytesIO()
    doc = _Doc(buf, company=ctx["company"], classification=ctx["classification"],
               report_id=ctx["report_id"])

    story: list = []
    story += _cover(st, ctx)
    story.append(NextPageTemplate("content"))
    story.append(PageBreak())

    toc = TableOfContents()
    toc.levelStyles = [
        ParagraphStyle("toc0", fontName=_FONT_SANS_BOLD, fontSize=11, leading=18, textColor=INK),
        ParagraphStyle("toc1", fontName=_FONT_SANS, fontSize=9.5, leading=15, leftIndent=12,
                       textColor=MUTED),
    ]
    story.append(_p("Contents", ParagraphStyle("TocTitle", parent=st["h1"])))
    story.append(toc)
    story.append(PageBreak())

    story.append(_p("Executive Summary", st["h1"]))
    story.append(_p(narrative.get("executive_summary"), st["body"]))
    story.append(_p(narrative.get("posture"), st["body"]))
    left = ctx.get("left_on_target") or []
    if left:
        story.append(_p(left_summary(left), st["body"]))
    story.append(Spacer(1, 4))
    story.append(_sev_summary_table(st, findings))
    story.append(PageBreak())

    story.append(_p("Engagement Overview", st["h1"]))
    story.append(_p(narrative.get("overview"), st["body"]))
    story.append(_p("Scope", st["h2"]))
    story.append(_p("Targets: " + (", ".join(ctx["session"].targets or []) or "unset"), st["body"]))
    story.append(_p("In-scope boundary: " + (", ".join(ctx["session"].scope or []) or "unrestricted"),
                    st["body"]))
    if ctx["session"].roe:
        story.append(_p("Rules of engagement: " + ctx["session"].roe, st["body"]))
    cut_short = ctx.get("cut_short") or []
    if cut_short:
        story.append(_p("Incomplete Testing", st["h2"]))
        for r in cut_short:
            story.append(_p(f"{r['name']}: {r['reason']}.", st["body"]))
            for title in r["notDone"]:
                story.append(_p(f"- {title}", st["body"]))
    story.append(_p("Methodology", st["h2"]))
    story.append(_p(narrative.get("methodology"), st["body"]))
    story.append(PageBreak())

    story.append(_p("Findings Summary", st["h1"]))
    if findings:
        story.append(_findings_index(st, findings, kind=ctx.get("kind", ""),
                                     operator_fields=ctx.get("operator_fields")))
    else:
        story.append(_p("No findings were recorded for this engagement.", st["body"]))

    if findings:
        story.append(PageBreak())
        story.append(_p("Detailed Findings", st["h1"]))
    evidence_map = ctx.get("evidence_map") or {}
    evidence_images = ctx.get("evidence_images") or {}
    for f in findings:
        story += _finding_detail(st, f, narrative, evidence_entries=evidence_map.get(f.id),
                                 images=evidence_images.get(f.id), kind=ctx.get("kind", ""),
                                 operator_fields=ctx.get("operator_fields"))

    hosts = ctx.get("hosts") or []
    if hosts:
        story.append(PageBreak())
        story.append(_p("Attack Surface", st["h1"]))
        rows = [[_p("Host", st["label"]), _p("IP", st["label"]), _p("Ports", st["label"]),
                 _p("Tech", st["label"]), _p("Source", st["label"])]]
        for h in hosts:
            rows.append([_verbatim(h.host, st["meta"]), _verbatim(h.ip or "-", st["meta"]), _p(_ports_text(h.ports), st["small"]),
                         _p(", ".join(h.tech or []) or "-", st["small"]), _p(h.source or "-", st["small"])])
        t = Table(rows, colWidths=[None, 28 * mm, 40 * mm, 36 * mm, 22 * mm], repeatRows=1, splitInRow=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), PANEL),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
                               ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                               ("LEFTPADDING", (0, 0), (-1, -1), 6), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        story.append(t)

    loot = ctx.get("loot") or []
    if loot:
        story.append(PageBreak())
        story.append(_p("Collected Artifacts", st["h1"]))
        story.append(_p("Credentials, tokens, and files obtained during the engagement. Treat as "
                        "sensitive.", st["small"]))
        rows = [[_p("Type", st["label"]), _p("Label", st["label"]), _p("Value", st["label"]),
                 _p("Source", st["label"])]]
        for x in loot:
            rows.append([_p(x.kind, st["small"]), _p(x.label, st["meta"]),
                         _verbatim((x.value or "")[:60], st["mono"]), _p(x.source or "-", st["small"])])
        t = Table(rows, colWidths=[20 * mm, None, 55 * mm, 26 * mm], repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), PANEL),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
                               ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                               ("LEFTPADDING", (0, 0), (-1, -1), 6), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        story.append(t)

    if left:
        story.append(PageBreak())
        story.append(_p("Left on Target", st["h1"]))
        story.append(_p("Changes this engagement made on the targets that were not removed, and connections that "
                        "were still open when this report was written. Remove or close them, or have the system "
                        "owner do it.", st["small"]))
        rows = [[_p("Type", st["label"]), _p("Where", st["label"]), _p("What", st["label"]),
                 _p("Why it is still there", st["label"])]]
        for a in left:
            rows.append([_p(a.kind, st["small"]), _verbatim(where_left(a), st["mono"]), _p(a.description or "-", st["small"]),
                         _p(a.note or "not yet cleaned up", st["small"])])
        t = Table(rows, colWidths=[18 * mm, 55 * mm, None, 40 * mm], repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), PANEL),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
                               ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                               ("LEFTPADDING", (0, 0), (-1, -1), 6), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(t)

    entities = ctx.get("intel") or []
    if entities:
        story.append(PageBreak())
        story.append(_p("Intelligence", st["h1"]))
        story.append(_p("Entities and exposures gathered from public sources.", st["small"]))
        rows = [[_p("Type", st["label"]), _p("Value", st["label"]), _p("Detail", st["label"]),
                 _p("Source", st["label"])]]
        for e in entities:
            rows.append([_p(e.type, st["small"]), _p(e.value, st["meta"]),
                         _p(e.label or "-", st["small"]), _p(e.source or "-", st["small"])])
        t = Table(rows, colWidths=[24 * mm, None, 45 * mm, 26 * mm], repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), PANEL),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
                               ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                               ("LEFTPADDING", (0, 0), (-1, -1), 6), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        story.append(t)

    files_reviewed = ctx.get("files_reviewed") or []
    if files_reviewed:
        story.append(PageBreak())
        story.append(_p("Files Reviewed", st["h1"]))
        count = len(files_reviewed)
        noun = "file" if count == 1 else "files"
        story.append(_p(f"{count} source {noun} named in the read commands recorded during this review.", st["small"]))
        shown_files = files_reviewed[:MAX_REVIEWED_FILES]
        if count > MAX_REVIEWED_FILES:
            shown_files = [*shown_files, f"and {count - MAX_REVIEWED_FILES} more"]
        story.append(_verbatim("\n".join(shown_files), st["mono"]))

    recs = narrative.get("recommendations") or []
    if recs:
        story.append(PageBreak())
        story.append(_p("Prioritized Recommendations", st["h1"]))
        for i, r in enumerate(recs, start=1):
            story.append(_p(f"{i}. {r}", st["body"]))

    doc.multiBuild(story)
    return buf.getvalue()
