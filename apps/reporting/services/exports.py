"""Report exports: HTML (rendered by the detail view), PDF, Excel and CSV.

Exports are generated from the stored report content, so every format carries the
same summary, findings, sources, confidence and publication date.
"""
import csv
import io

from django.utils import timezone


def _rows(report):
    yield ("Report", report.title)
    yield ("Type", report.get_kind_display())
    yield ("Publication date", report.publication_date.date().isoformat())
    yield ("Period", f"{report.period_start or '—'} to {report.period_end or '—'}")
    yield ("Confidence", f"{report.get_confidence_display()} — {report.confidence_note}")
    yield ("Access", report.get_access_level_display())
    yield ("Executive summary", report.executive_summary)


def as_csv(report):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Field", "Value"])
    for row in _rows(report):
        writer.writerow(row)
    writer.writerow([])
    writer.writerow(["Findings"])
    writer.writerow(["Heading", "Body", "Linked records"])
    for finding in report.findings or []:
        links = "; ".join(f"{record.get('label')} ({record.get('url')})"
                          for record in finding.get("records", []))
        writer.writerow([finding.get("heading", ""), finding.get("body", ""), links])
    writer.writerow([])
    writer.writerow(["Sources"])
    writer.writerow(["Title", "URL", "Date"])
    for source in report.sources or []:
        writer.writerow([source.get("title", ""), source.get("url", ""), source.get("date", "")])
    return buffer.getvalue().encode("utf-8")


def as_xlsx(report):
    from openpyxl import Workbook
    from openpyxl.styles import Font

    workbook = Workbook()
    summary = workbook.active
    summary.title = "Summary"
    summary.append(["Field", "Value"])
    for cell in summary["A1:B1"][0]:
        cell.font = Font(bold=True)
    for row in _rows(report):
        summary.append(list(row))
    summary.column_dimensions["A"].width = 22
    summary.column_dimensions["B"].width = 100

    findings = workbook.create_sheet("Findings")
    findings.append(["Heading", "Body", "Linked records"])
    for cell in findings["A1:C1"][0]:
        cell.font = Font(bold=True)
    for finding in report.findings or []:
        links = "; ".join(f"{record.get('label')} ({record.get('url')})"
                          for record in finding.get("records", []))
        findings.append([finding.get("heading", ""), finding.get("body", ""), links])
    findings.column_dimensions["A"].width = 34
    findings.column_dimensions["B"].width = 100
    findings.column_dimensions["C"].width = 60

    sources = workbook.create_sheet("Sources")
    sources.append(["Title", "URL", "Date"])
    for source in report.sources or []:
        sources.append([source.get("title", ""), source.get("url", ""), source.get("date", "")])
    sources.column_dimensions["A"].width = 50
    sources.column_dimensions["B"].width = 60

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def as_pdf(report):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    buffer = io.BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                                 topMargin=18 * mm, bottomMargin=18 * mm,
                                 title=report.title, author="PNG Political Observatory")
    styles = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=styles["BodyText"], fontSize=9.5, leading=13)
    small = ParagraphStyle("small", parent=body, fontSize=8, textColor="#555555")
    heading = ParagraphStyle("heading", parent=styles["Heading2"], fontSize=11.5, spaceBefore=8, spaceAfter=3)

    def escape(text):
        return (str(text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))

    story = [
        Paragraph(escape(report.title), styles["Title"]),
        Paragraph(escape(f"{report.get_kind_display()} · published "
                         f"{report.publication_date.date().isoformat()}"), small),
        Spacer(1, 6),
        Paragraph(escape(f"Confidence: {report.get_confidence_display()} — {report.confidence_note}"), small),
        Paragraph(escape(f"Period: {report.period_start or '—'} to {report.period_end or '—'}"), small),
        Spacer(1, 8),
        Paragraph("Executive summary", heading),
        Paragraph(escape(report.executive_summary), body),
    ]
    for finding in report.findings or []:
        story.append(Paragraph(escape(finding.get("heading", "")), heading))
        story.append(Paragraph(escape(finding.get("body", "")), body))
        for record in finding.get("records", []):
            story.append(Paragraph(escape(f"• {record.get('label', '')}"), small))
    if report.sources:
        story.append(Paragraph("Sources", heading))
        for source in report.sources:
            story.append(Paragraph(escape(f"{source.get('title', '')} {source.get('date', '')} "
                                          f"{source.get('url', '')}"), small))
    story.append(Spacer(1, 10))
    story.append(Paragraph(escape(
        f"Generated {timezone.now().date().isoformat()} by the PNG Political Observatory. "
        "Only verified records are included. This report is not a source in itself."), small))
    document.build(story)
    return buffer.getvalue()


EXPORTERS = {"csv": as_csv, "xlsx": as_xlsx, "pdf": as_pdf}
CONTENT_TYPES = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}
