import io
from typing import Tuple
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def normalize_nhs_number(raw: str) -> str:
    return "".join(ch for ch in (raw or "") if ch.isdigit())


def validate_nhs_number_mod11(raw: str) -> Tuple[bool, str]:
    """Validate a 10-digit NHS Number using the standard NHS Modulo-11 algorithm."""
    digits = normalize_nhs_number(raw)
    if len(digits) != 10:
        return False, f"Expected 10 digits, got {len(digits)}."
    if len(set(digits)) == 1:
        return False, "Repeated identical digits are invalid NHS Numbers."

    total = sum(int(digits[i]) * (10 - i) for i in range(9))
    remainder = total % 11
    check_digit = 11 - remainder
    if check_digit == 11:
        check_digit = 0
    if check_digit == 10:
        return False, "Computed Modulo-11 check digit is 10 (unusable NHS Number)."
    if check_digit != int(digits[9]):
        return False, f"Modulo-11 check failed (expected check digit {check_digit}, got {digits[9]})."
    return True, "Valid 10-digit NHS Number (Modulo-11 verified)."


def format_nhs_number(raw: str) -> str:
    d = normalize_nhs_number(raw)
    if len(d) == 10:
        return f"{d[:3]} {d[3:6]} {d[6:]}"
    return raw


def generate_sample_fasgc_pdf(meta: dict) -> bytes:
    """Generate a realistic synthetic NHS GMS Prenatal Trio Genomic Report PDF (R21 / TP416 / TP260)."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title=f"FASGC Trio Genomic Report - {meta.get('lab_report_id', 'SAMPLE')}",
        author=meta.get("reporting_gms_name", "Central and South GMS"),
    )

    styles = getSampleStyleSheet()
    h_banner = ParagraphStyle(
        "Banner",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=16,
        textColor=colors.white,
    )
    h_sub = ParagraphStyle(
        "Sub",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=13,
        textColor=colors.HexColor("#003087"),
        spaceBefore=8,
        spaceAfter=4,
    )
    body = ParagraphStyle(
        "Body",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=12.5,
        textColor=colors.HexColor("#212b32"),
    )
    small = ParagraphStyle(
        "Small",
        parent=styles["Normal"],
        fontName="Helvetica-Oblique",
        fontSize=7.8,
        leading=10,
        textColor=colors.HexColor("#4c6272"),
    )

    story = []

    status_label = str(meta.get("report_status", "final")).upper()
    banner_tbl = Table(
        [
            [
                Paragraph(
                    f"NHS GENOMIC MEDICINE SERVICE — PRENATAL TRIO GENOMIC REPORT ({status_label})",
                    h_banner,
                ),
                Paragraph("<b>SYNTHETIC PoC RECORD</b>", h_banner),
            ]
        ],
        colWidths=[135 * mm, 43 * mm],
    )
    banner_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#005eb8")),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.append(banner_tbl)
    story.append(Spacer(1, 5 * mm))

    story.append(
        Paragraph(
            f"<b>Reporting Laboratory:</b> {meta.get('reporting_gms_name')} "
            f"(ODS: {meta.get('reporting_gms_ods', 'RQ3')}) — Source System: <b>{meta.get('source_system', 'SHIRE')}</b>",
            body,
        )
    )
    story.append(Spacer(1, 3 * mm))

    story.append(Paragraph("1. Index Patient (Mother) & Trio Identifiers", h_sub))
    demo_rows = [
        ["Lab Report ID", meta.get("lab_report_id", ""), "Test Directory Code", meta.get("test_code", "R21")],
        [
            "Mother NHS Number",
            format_nhs_number(meta.get("mother_nhs_number", "")),
            "Local Fetal ID",
            f"{meta.get('fetal_id', '')} (Assigner ODS: {meta.get('requesting_ods', '')})",
        ],
        [
            "Father NHS Number",
            format_nhs_number(meta.get("father_nhs_number", "")) or "Not provided",
            "Requesting Clinician",
            meta.get("requesting_clinician", ""),
        ],
        [
            "Clinical Effective Date",
            str(meta.get("effective_datetime_str", "")),
            "Report Status",
            status_label
            + (f" (Replaces {meta.get('replaces_report_id')})" if meta.get("replaces_report_id") else ""),
        ],
    ]
    demo_tbl = Table(demo_rows, colWidths=[38 * mm, 51 * mm, 38 * mm, 51 * mm])
    demo_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f0f4f5")),
                ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#f0f4f5")),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d8dde0")),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(demo_tbl)
    story.append(Spacer(1, 4 * mm))

    story.append(Paragraph("2. Clinical Indication & Prenatal Trio Summary", h_sub))
    finding_text = meta.get(
        "clinical_summary",
        (
            "Rapid prenatal trio exome sequencing performed following antenatal ultrasound detection of "
            "increased nuchal translucency and cardiac outflow tract anomaly. Maternal, paternal, and fetal "
            "samples analysed concurrently in accordance with National Genomic Test Directory criteria."
        ),
    )
    story.append(Paragraph(finding_text, body))
    story.append(Spacer(1, 3 * mm))

    trio_rows = [
        ["Trio Member", "Sample / Identifier", "Segregation / Interpretation Summary"],
        ["Fetus (Proband)", meta.get("fetal_id", ""), "Heterozygous pathogenic FGFR1 variant detected (de novo)."],
        [
            "Mother (Index Record)",
            format_nhs_number(meta.get("mother_nhs_number", "")),
            "Variant NOT detected in maternal leukocyte DNA.",
        ],
        [
            "Father (Trio Partner)",
            format_nhs_number(meta.get("father_nhs_number", "")) or "Sample analysed",
            "Variant NOT detected in paternal leukocyte DNA.",
        ],
    ]
    trio_tbl = Table(trio_rows, colWidths=[38 * mm, 45 * mm, 95 * mm])
    trio_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#003087")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d8dde0")),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(trio_tbl)
    story.append(Spacer(1, 6 * mm))

    story.append(
        Paragraph(
            "<b>UGR Indexing Notice:</b> Indexed against the Mother's NHS Number in the Unified Genomic Record (UGR) "
            "with a National Record Locator (NRL) pointer for authorised direct-care discovery via NCRS. "
            "Generated with synthetic data for GMS Laboratory FHIR R4 Messaging Proof of Concept.",
            small,
        )
    )

    doc.build(story)
    return buf.getvalue()
