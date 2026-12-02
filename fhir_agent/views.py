import json
from pathlib import Path
from django.conf import settings
from django.contrib import messages
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_exempt

from fhir_agent.management.commands.process_lims_dropfolder import (
    process_inbox_once,
    seed_sample_dropfolder_export,
)
from fhir_agent.models import ReportSubmission
from fhir_agent.services.fhir_builder import (
    decode_and_verify_pdf_from_bundle,
    make_display_bundle,
)
from fhir_agent.services.mesh_pipeline import ensure_dropfolders, execute_lab_fhir_pipeline


def ensure_initial_demo_data() -> None:
    """Seed three illustrative scenarios on first launch so the workspace is immediately ready to demo."""
    if ReportSubmission.objects.exists():
        return

    # 1. Standard accepted R21 trio submission from SHIRE
    execute_lab_fhir_pipeline(
        payload={
            "lab_report_id": "BWC-SHIRE-R21-2026-00104",
            "source_system": "SHIRE",
            "mother_nhs_number": "9434765919",
            "father_nhs_number": "9434765870",
            "fetal_id": "RRK-FMU-2026-0104",
            "requesting_ods": "RRK",
            "requesting_clinician": "Dr. A. Patel (Fetal Medicine Consultant)",
            "test_code": "R21",
            "report_status": "final",
            "sensitive_withhold": False,
        },
        intake_channel="SHIRE Export (Seed)",
    )

    # 2. Open Decision 5 — Lab-side sensitivity suppression
    execute_lab_fhir_pipeline(
        payload={
            "lab_report_id": "BWC-OPM-TP416-2026-00105",
            "source_system": "OPM",
            "mother_nhs_number": "9434765870",
            "fetal_id": "RQ3-FMU-2026-0105",
            "requesting_ods": "RQ3",
            "requesting_clinician": "Dr. H. Evans (Clinical Genetics)",
            "test_code": "TP416",
            "report_status": "final",
            "sensitive_withhold": True,
            "sensitivity_reason": "Safeguarding / restricted antenatal record flagged in OPM (OD5 hold).",
        },
        intake_channel="OPM Export (Seed)",
    )

    # 3. Section 8.4 / Risk R13 — Core Broker PDS failure returning FHIR OperationOutcome over MESH
    execute_lab_fhir_pipeline(
        payload={
            "lab_report_id": "BWC-SHIRE-R21-2026-00106",
            "source_system": "SHIRE",
            "mother_nhs_number": "9990000000",
            "fetal_id": "RRK-FMU-2026-0106",
            "requesting_ods": "RRK",
            "requesting_clinician": "Dr. L. Chen (Fetal Medicine)",
            "test_code": "R21",
            "report_status": "final",
            "sensitive_withhold": False,
        },
        intake_channel="SHIRE Export (Seed)",
    )


def workspace_view(request):
    ensure_initial_demo_data()
    dirs = ensure_dropfolders()
    submissions = list(ReportSubmission.objects.prefetch_related("audit_steps").all())

    selected_id = request.GET.get("selected")
    active_tab = request.GET.get("tab", "fhir")
    if active_tab not in {"fhir", "roundtrip", "mesh", "questions"}:
        active_tab = "fhir"

    selected = None
    if selected_id:
        selected = next((s for s in submissions if str(s.id) == selected_id), None)
    if selected is None and submissions:
        # Prefer showing the latest FHIR-packaged submission first
        selected = next((s for s in submissions if s.fhir_bundle_json), submissions[0])

    display_bundle_str = ""
    broker_response_str = ""
    mesh_headers_str = ""
    roundtrip_check = None

    if selected:
        if selected.fhir_bundle_json:
            display_bundle_str = json.dumps(make_display_bundle(selected.fhir_bundle_json), indent=2)
            try:
                rt = decode_and_verify_pdf_from_bundle(selected.fhir_bundle_json)
                roundtrip_check = {k: v for k, v in rt.items() if k != "pdf_bytes"}
            except Exception as exc:
                roundtrip_check = {"verified": False, "error": str(exc)}
        if selected.broker_response_json:
            broker_response_str = json.dumps(selected.broker_response_json, indent=2)
        if selected.mesh_headers_json:
            mesh_headers_str = json.dumps(selected.mesh_headers_json, indent=2)

    latest_accepted = next((s for s in submissions if s.pipeline_state == "BROKER_ACCEPTED"), None)

    folder_counts = {
        "mesh_outbox": len(list(dirs["mesh_outbox"].glob("*.fhir.json"))),
        "mesh_inbox": len(list(dirs["mesh_inbox"].glob("*.fhir.json"))),
        "suppressed": len(list(dirs["suppressed"].glob("*.json"))),
    }

    context = {
        "submissions": submissions,
        "selected": selected,
        "active_tab": active_tab,
        "display_bundle_str": display_bundle_str,
        "broker_response_str": broker_response_str,
        "mesh_headers_str": mesh_headers_str,
        "roundtrip_check": roundtrip_check,
        "latest_accepted_id": latest_accepted.lab_report_id if latest_accepted else "BWC-SHIRE-R21-2026-00104",
        "now_dt_local": timezone.localtime(timezone.now()).strftime("%Y-%m-%dT%H:%M"),
        "next_seq": ReportSubmission.objects.count() + 101,
        "folder_counts": folder_counts,
        "docx_available": settings.COMPANION_DOCX_PATH.exists(),
    }
    return render(request, "fhir_agent/workspace.html", context)


def submit_report_view(request):
    if request.method != "POST":
        return redirect("workspace")

    uploaded_pdf = request.FILES.get("pdf_file")
    pdf_bytes = uploaded_pdf.read() if uploaded_pdf else None
    pdf_filename = uploaded_pdf.name if uploaded_pdf else None

    payload = {
        "lab_report_id": request.POST.get("lab_report_id", ""),
        "source_system": request.POST.get("source_system", "SHIRE"),
        "mother_nhs_number": request.POST.get("mother_nhs_number", ""),
        "father_nhs_number": request.POST.get("father_nhs_number", ""),
        "fetal_id": request.POST.get("fetal_id", ""),
        "requesting_ods": request.POST.get("requesting_ods", "RRK"),
        "requesting_clinician": request.POST.get("requesting_clinician", ""),
        "test_code": request.POST.get("test_code", "R21"),
        "report_status": request.POST.get("report_status", "final"),
        "replaces_report_id": request.POST.get("replaces_report_id", ""),
        "effective_datetime": request.POST.get("effective_datetime", ""),
        "sensitive_withhold": request.POST.get("sensitive_withhold") == "on",
        "sensitivity_reason": request.POST.get("sensitivity_reason", ""),
    }

    sub = execute_lab_fhir_pipeline(
        payload=payload,
        pdf_bytes=pdf_bytes,
        pdf_filename=pdf_filename,
        intake_channel="Manual / LIMS Form",
    )

    if sub.pipeline_state == "BROKER_ACCEPTED":
        messages.success(
            request,
            f"{sub.lab_report_id}: Packaged as FHIR R4 Bundle ({sub.base64_size_bytes:,} B Base64 PDF), "
            f"sent via MESH ({sub.mesh_message_id}), and accepted by simulated Core Broker.",
        )
    elif sub.pipeline_state == "SUPPRESSED_LOCAL":
        messages.warning(
            request,
            f"{sub.lab_report_id}: Withheld locally by Sensitivity Gate (Open Decision 5). Zero national traffic sent.",
        )
    else:
        messages.error(
            request,
            f"{sub.lab_report_id}: Completed with state '{sub.get_pipeline_state_display()}' — inspect MESH OperationOutcome.",
        )

    target_tab = "mesh" if sub.pipeline_state == "MESH_EXCEPTION" else "fhir"
    return redirect(f"/?selected={sub.id}&tab={target_tab}")


def run_dropfolder_agent_view(request):
    if request.method == "POST":
        source_sys = request.POST.get("watcher_source", "OPM")
        seed_sample_dropfolder_export(source_system=source_sys)
        processed = process_inbox_once()
        if processed:
            latest = processed[-1]
            messages.success(
                request,
                f"Option 3 Folder Agent picked up {latest.lab_report_id}.pdf + .meta.json via atomic move, "
                f"validated HL7 FHIR R4 Bundle, and dispatched MESH message {latest.mesh_message_id}.",
            )
            return redirect(f"/?selected={latest.id}&tab=fhir")
    return redirect("workspace")


def download_fhir_bundle_view(request, pk):
    sub = get_object_or_404(ReportSubmission, pk=pk)
    if not sub.fhir_bundle_json:
        raise Http404("No FHIR Bundle exists for this submission (withheld or failed pre-packaging).")
    content = json.dumps(sub.fhir_bundle_json, indent=2)
    resp = HttpResponse(content, content_type="application/fhir+json")
    dl = request.GET.get("download") == "1"
    if dl:
        resp["Content-Disposition"] = f'attachment; filename="{sub.lab_report_id}.bundle.fhir.json"'
    return resp


@xframe_options_exempt
def decoded_pdf_roundtrip_view(request, pk):
    """Live Base64 decode of DiagnosticReport.presentedForm[0].data directly from stored FHIR Bundle JSON."""
    sub = get_object_or_404(ReportSubmission, pk=pk)
    if not sub.fhir_bundle_json:
        raise Http404("No FHIR Bundle payload stored for this submission.")
    rt = decode_and_verify_pdf_from_bundle(sub.fhir_bundle_json)
    resp = HttpResponse(rt["pdf_bytes"], content_type="application/pdf")
    disp = "attachment" if request.GET.get("download") == "1" else "inline"
    resp["Content-Disposition"] = f'{disp}; filename="{sub.lab_report_id}_roundtrip_decoded.pdf"'
    resp["X-FHIR-SHA1-Verified"] = str(rt["verified"])
    return resp


def download_companion_docx_view(request):
    path = settings.COMPANION_DOCX_PATH
    if not path.exists():
        raise Http404("Companion .docx file not found.")
    return FileResponse(
        open(path, "rb"),
        as_attachment=True,
        filename="FASGC_UGR_Lab_Questions_and_Scoping_DRAFT.docx",
    )


def download_project_zip_view(request):
    import io
    import zipfile

    skip_dirs = {".venv", "venv", "__pycache__", "lims_dropfolder", "media", ".git", ".pytest_cache"}
    skip_files = {"db.sqlite3"}
    buf = io.BytesIO()
    base = settings.BASE_DIR
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(base.rglob("*")):
            rel_parts = p.relative_to(base).parts
            if any(part in skip_dirs for part in rel_parts):
                continue
            if p.is_file() and p.name not in skip_files and not p.name.endswith(".pyc"):
                zf.write(p, arcname=str(Path("fasgc_fhir_poc") / p.relative_to(base)))
    buf.seek(0)
    return FileResponse(buf, as_attachment=True, filename="fasgc_fhir_poc.zip")


def api_submissions_list(request):
    items = [
        {
            "id": str(s.id),
            "lab_report_id": s.lab_report_id,
            "source_system": s.source_system,
            "test_code": s.test_code,
            "report_status": s.report_status,
            "mother_nhs_number": s.mother_nhs_number,
            "fetal_id": s.fetal_id,
            "pipeline_state": s.pipeline_state,
            "fhir_r4_valid": s.fhir_r4_valid,
            "pdf_size_bytes": s.pdf_size_bytes,
            "base64_size_bytes": s.base64_size_bytes,
            "mesh_message_id": s.mesh_message_id,
            "bundle_url": f"/submissions/{s.id}/fhir-json/" if s.fhir_bundle_json else None,
        }
        for s in ReportSubmission.objects.all()
    ]
    return JsonResponse({"count": len(items), "results": items})
