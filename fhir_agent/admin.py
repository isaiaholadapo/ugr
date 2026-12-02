from django.contrib import admin
from .models import AuditStep, ReportSubmission


class AuditStepInline(admin.TabularInline):
    model = AuditStep
    extra = 0
    readonly_fields = ("step_order", "stage_code", "stage_label", "status", "detail", "timestamp")


@admin.register(ReportSubmission)
class ReportSubmissionAdmin(admin.ModelAdmin):
    list_display = (
        "lab_report_id",
        "source_system",
        "test_code",
        "report_status",
        "mother_nhs_number",
        "fetal_id",
        "pipeline_state",
        "fhir_r4_valid",
        "created_at",
    )
    list_filter = ("pipeline_state", "source_system", "test_code", "report_status", "sensitive_withhold")
    search_fields = ("lab_report_id", "mother_nhs_number", "fetal_id", "mesh_message_id")
    inlines = [AuditStepInline]
