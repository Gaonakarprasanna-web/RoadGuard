from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.db.models import Count, Q
from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from anomalies.models import Anomaly


REPORT_COLUMNS = [
    "Report ID",
    "Anomaly Type",
    "Severity Level",
    "Latitude",
    "Longitude",
    "Location Address",
    "Detection Timestamp",
    "Device ID / User Name",
    "Status",
]


def filtered_anomaly_queryset(params, user):
    queryset = Anomaly.objects.select_related("reported_by").all()
    if not user.is_staff:
        queryset = queryset.filter(reported_by=user)

    start_date = params.get("start_date")
    end_date = params.get("end_date")
    severity = params.get("severity")
    status = params.get("status")
    location = params.get("location")
    username = params.get("user")

    if start_date:
        queryset = queryset.filter(detected_at__date__gte=start_date)
    if end_date:
        queryset = queryset.filter(detected_at__date__lte=end_date)
    if severity:
        queryset = queryset.filter(severity=severity)
    if status:
        queryset = queryset.filter(status=status)
    if location:
        queryset = queryset.filter(
            Q(road_name__icontains=location) | Q(city__icontains=location) | Q(region__icontains=location)
        )
    if username and user.is_staff:
        queryset = queryset.filter(reported_by__username__icontains=username)

    return queryset.order_by("-detected_at")


def location_address(anomaly):
    parts = [anomaly.road_name, anomaly.city, anomaly.region]
    return ", ".join(part for part in parts if part) or "Unknown location"


def reporter_or_device(anomaly):
    if anomaly.reported_by_id:
        return anomaly.reported_by.get_full_name() or anomaly.reported_by.username
    return anomaly.device_id or anomaly.source or "Unknown"


def status_label(anomaly):
    if anomaly.status == Anomaly.FIXED:
        return "Repaired"
    return anomaly.get_status_display()


def anomaly_report_row(anomaly):
    detected_at = timezone.localtime(anomaly.detected_at).strftime("%Y-%m-%d %H:%M")
    return [
        f"RG-{anomaly.id:05d}",
        anomaly.get_anomaly_type_display(),
        anomaly.get_severity_display(),
        str(anomaly.latitude or ""),
        str(anomaly.longitude or ""),
        location_address(anomaly),
        detected_at,
        reporter_or_device(anomaly),
        status_label(anomaly),
    ]


def export_filename(extension):
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    return f"roadguard-anomaly-report-{stamp}.{extension}"


def build_report_excel(queryset):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "RoadGuard Report"

    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(REPORT_COLUMNS))
    title_cell = sheet.cell(row=1, column=1, value="RoadGuard Road Anomaly Report")
    title_cell.font = Font(size=16, bold=True, color="FFFFFF")
    title_cell.fill = PatternFill("solid", fgColor="1F4E78")
    title_cell.alignment = Alignment(horizontal="center")

    summary = report_summary(queryset)
    sheet.append([])
    sheet.append(["Total Reports", summary["total"], "Pending", summary["pending"], "Verified", summary["verified"], "Repaired", summary["repaired"]])
    sheet.append(["High Severity", summary["high"], "Medium Severity", summary["medium"], "Low Severity", summary["low"]])
    sheet.append([])
    sheet.append(REPORT_COLUMNS)

    header_row = sheet.max_row
    for cell in sheet[header_row]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="274472")
        cell.alignment = Alignment(horizontal="center")

    for anomaly in queryset:
        sheet.append(anomaly_report_row(anomaly))

    for row in sheet.iter_rows(min_row=1, max_row=sheet.max_row):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    widths = [14, 18, 16, 14, 14, 34, 22, 24, 14]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width

    buffer = BytesIO()
    workbook.save(buffer)
    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{export_filename("xlsx")}"'
    return response


def report_summary(queryset):
    rows = queryset.values("severity", "status").annotate(total=Count("id"))
    summary = {
        "total": queryset.count(),
        "pending": 0,
        "verified": 0,
        "repaired": 0,
        "high": 0,
        "medium": 0,
        "low": 0,
    }
    for row in rows:
        status = row["status"]
        severity = row["severity"]
        total = row["total"]
        if status == Anomaly.PENDING:
            summary["pending"] += total
        elif status == Anomaly.VERIFIED:
            summary["verified"] += total
        elif status == Anomaly.FIXED:
            summary["repaired"] += total
        if severity in summary:
            summary[severity] += total
    return summary


def build_report_pdf(queryset):
    rows = list(queryset[:500])
    summary = report_summary(queryset)
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        rightMargin=0.35 * inch,
        leftMargin=0.35 * inch,
        topMargin=0.35 * inch,
        bottomMargin=0.35 * inch,
        title="RoadGuard Road Anomaly Report",
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "RoadGuardTitle",
        parent=styles["Title"],
        textColor=colors.HexColor("#1F4E78"),
        alignment=TA_CENTER,
        fontSize=20,
        spaceAfter=6,
    )
    subtitle_style = ParagraphStyle("Subtitle", parent=styles["Normal"], alignment=TA_CENTER, textColor=colors.HexColor("#4B5563"))
    cell_style = ParagraphStyle("Cell", parent=styles["BodyText"], fontSize=7, leading=9)

    story = []
    logo_path = Path(settings.BASE_DIR) / "static" / "roadguard-brand-logo.png"
    if logo_path.exists():
        story.append(Image(str(logo_path), width=1.1 * inch, height=1.1 * inch, hAlign="CENTER"))
    story.append(Paragraph("RoadGuard", title_style))
    story.append(Paragraph("Road Anomaly Detection System - Export Report", subtitle_style))
    story.append(Spacer(1, 0.12 * inch))

    summary_data = [
        ["Total Reports", summary["total"], "Pending", summary["pending"], "Verified", summary["verified"], "Repaired", summary["repaired"]],
        ["High Severity", summary["high"], "Medium Severity", summary["medium"], "Low Severity", summary["low"], "Generated", timezone.localtime().strftime("%Y-%m-%d %H:%M")],
    ]
    summary_table = Table(summary_data, hAlign="LEFT")
    summary_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EEF5FC")),
        ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#111827")),
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(summary_table)
    story.append(Spacer(1, 0.18 * inch))

    table_data = [REPORT_COLUMNS]
    for anomaly in rows:
        report_row = anomaly_report_row(anomaly)
        table_data.append([Paragraph(str(value), cell_style) for value in report_row])

    table = Table(table_data, repeatRows=1, colWidths=[0.72 * inch, 1.0 * inch, 0.82 * inch, 0.8 * inch, 0.8 * inch, 1.8 * inch, 1.05 * inch, 1.25 * inch, 0.75 * inch])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F4E78")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 7),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("PADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(table)

    evidence = next((anomaly.evidence_image for anomaly in rows if anomaly.evidence_image), None)
    if evidence:
        story.append(Spacer(1, 0.18 * inch))
        story.append(Paragraph("Image Evidence Sample", styles["Heading3"]))
        try:
            story.append(Image(evidence.path, width=2.4 * inch, height=1.6 * inch))
        except (OSError, ValueError):
            pass

    doc.build(story)
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{export_filename("pdf")}"'
    return response
