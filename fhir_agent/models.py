import uuid
from django.db import models


class ReportSubmission(models.Model):
    SOURCE_CHOICES = [
        ("SHIRE", "SHIRE LIMS (BWC)"),
        ("OPM", "OPM Reporting System"),
    ]
    TEST_CODE_CHOICES = [
        ("R21", "R21 — Fetal anomaly with a genetic cause (Transitioning)"),
        ("TP416", "TP416 — Fetal anomaly with suspected genomic cause"),
        ("TP260", "TP260 — Rapid prenatal genomic testing"),
    ]
    STATUS_CHOICES = [
        ("preliminary", "Preliminary"),
        ("final", "Final"),
        ("amended", "Amended (Supersedes prior report)"),
    ]
    STATE_CHOICES = [
        ("SUPPRESSED_LOCAL", "Withheld at Source (Sensitivity Gate — OD5)"),
        ("VALIDATION_FAILED", "Local FHIR / Metadata Validation Failed"),
        ("BROKER_ACCEPTED", "MESH Delivered & Core Broker Accepted"),
        ("MESH_EXCEPTION", "MESH Exception Returned (Core Broker / PDS Error)"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lab_report_id = models.CharField(max_length=80, db_index=True)
    source_system = models.CharField(max_length=16, choices=SOURCE_CHOICES, default="SHIRE")
    intake_channel = models.CharField(max_length=32, default="Web Intake")

    # Section 6.1 Mandatory & Optional Clinical Metadata
    mother_nhs_number = models.CharField(max_length=16, db_index=True)
    father_nhs_number = models.CharField(max_length=16, blank=True, default="")
    fetal_id = models.CharField(max_length=80)
    requesting_ods = models.CharField(max_length=16, default="RRK")
    requesting_clinician = models.CharField(max_length=140)
    reporting_gms_ods = models.CharField(max_length=16, default="RQ3")
    reporting_gms_name = models.CharField(
        max_length=160,
        default="Birmingham Women's and Children's NHS Foundation Trust",
    )
    test_code = models.CharField(max_length=16, choices=TEST_CODE_CHOICES, default="R21")
    report_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="final")
    replaces_report_id = models.CharField(max_length=80, blank=True, default="")

    # Section 6.3 Date Distinction
    effective_datetime = models.DateTimeField()
    issued_datetime = models.DateTimeField()

    # Open Decision 5 — Sensitivity Suppression at Source
    sensitive_withhold = models.BooleanField(default=False)
    sensitivity_reason = models.CharField(max_length=240, blank=True, default="")

    # PDF & Base64 Integrity Metrics
    pdf_filename = models.CharField(max_length=160, blank=True, default="")
    pdf_file = models.FileField(upload_to="lims_pdfs/", null=True, blank=True)
    pdf_size_bytes = models.IntegerField(default=0)
    base64_size_bytes = models.IntegerField(default=0)
    pdf_sha1_b64 = models.CharField(max_length=64, blank=True, default="")

    # Validation & FHIR Payload
    nhs_mod11_valid = models.BooleanField(default=False)
    fhir_r4_valid = models.BooleanField(default=False)
    fhir_validation_summary = models.TextField(blank=True, default="")
    fhir_bundle_json = models.JSONField(null=True, blank=True)

    # MESH & Simulated Core Broker Outcome (Option 3 + Sec 8.4)
    pipeline_state = models.CharField(max_length=32, choices=STATE_CHOICES)
    mesh_message_id = models.CharField(max_length=64, blank=True, default="")
    mesh_workflow_id = models.CharField(max_length=64, default="GENOMICS_FASGC_FHIR_V1")
    mesh_headers_json = models.JSONField(null=True, blank=True)
    broker_response_json = models.JSONField(null=True, blank=True)
    ugr_diagnostic_report_url = models.CharField(max_length=240, blank=True, default="")
    nrl_pointer_id = models.CharField(max_length=80, blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.lab_report_id} ({self.test_code} — {self.pipeline_state})"

    @property
    def overhead_pct(self) -> float:
        if not self.pdf_size_bytes:
            return 0.0
        return round(((self.base64_size_bytes - self.pdf_size_bytes) / self.pdf_size_bytes) * 100.0, 1)

    @property
    def mesh_limit_pct(self) -> float:
        if not self.base64_size_bytes:
            return 0.0
        # NHS MESH max payload = 100 MB
        return round((self.base64_size_bytes / (100 * 1024 * 1024)) * 100.0, 4)


class AuditStep(models.Model):
    STATUS_CHOICES = [
        ("PASS", "Pass"),
        ("BLOCK", "Blocked / Suppressed"),
        ("FAIL", "Error / Exception"),
        ("INFO", "Info"),
    ]

    submission = models.ForeignKey(
        ReportSubmission,
        on_delete=models.CASCADE,
        related_name="audit_steps",
    )
    step_order = models.PositiveSmallIntegerField()
    stage_code = models.CharField(max_length=40)
    stage_label = models.CharField(max_length=120)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="PASS")
    detail = models.TextField()
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["step_order", "id"]
