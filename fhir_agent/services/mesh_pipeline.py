import json
import uuid
from datetime import datetime
from django.conf import settings
from django.core.files.base import ContentFile
from django.utils import timezone

from fhir_agent.models import AuditStep, ReportSubmission
from fhir_agent.services.fhir_builder import build_and_validate_fasgc_bundle
from fhir_agent.services.nhs_utils import (
    generate_sample_fasgc_pdf,
    normalize_nhs_number,
    validate_nhs_number_mod11,
)

# Simulated Spine PDS exception test number (demonstrates Section 8.4 & Risk R13)
SIMULATED_PDS_MISMATCH_NHS_NUMBERS = {"9990000000", "9434765820"}


def ensure_dropfolders() -> dict:
    root = settings.LIMS_DROPFOLDER
    subdirs = {
        "inbox": root / "inbox",
        "processing": root / "processing",
        "mesh_outbox": root / "mesh_outbox",
        "mesh_inbox": root / "mesh_inbox",
        "suppressed": root / "suppressed",
    }
    for path in subdirs.values():
        path.mkdir(parents=True, exist_ok=True)
    return subdirs


def execute_lab_fhir_pipeline(
    payload: dict,
    pdf_bytes: bytes | None = None,
    pdf_filename: str | None = None,
    intake_channel: str = "Web Intake",
) -> ReportSubmission:
    """
    Execute the GMS Lab FHIR R4 Messaging Agent pipeline (Section 6, Steps 1–2, Option 3):
      1. LIMS / OPM Intake
      2. Open Decision 5 Sensitivity Gate (suppresses at source before MESH)
      3. Pre-flight PDF & NHS Modulo-11 Check
      4. Base64 PDF Encoding + SHA-1 Hash + HL7 FHIR R4B Bundle Validation
      5. MESH Outbox Dispatch & Simulated Genomics Core Broker Acknowledgement / OperationOutcome
    """
    dirs = ensure_dropfolders()
    issued_dt = timezone.now()

    eff_raw = payload.get("effective_datetime")
    if isinstance(eff_raw, datetime):
        effective_dt = eff_raw if timezone.is_aware(eff_raw) else timezone.make_aware(eff_raw)
    elif isinstance(eff_raw, str) and eff_raw.strip():
        parsed = datetime.fromisoformat(eff_raw.strip())
        effective_dt = parsed if timezone.is_aware(parsed) else timezone.make_aware(parsed)
    else:
        effective_dt = issued_dt

    mother_nhs = normalize_nhs_number(payload.get("mother_nhs_number", ""))
    father_nhs = normalize_nhs_number(payload.get("father_nhs_number", ""))
    lab_report_id = (payload.get("lab_report_id") or f"BWC-R21-{issued_dt.strftime('%Y%m%d-%H%M%S')}").strip()
    source_system = payload.get("source_system", "SHIRE")
    test_code = payload.get("test_code", "R21")
    report_status = payload.get("report_status", "final")
    replaces_report_id = (payload.get("replaces_report_id") or "").strip()
    fetal_id = (payload.get("fetal_id") or "RRK-FMU-2026-0412").strip()
    requesting_ods = (payload.get("requesting_ods") or "RRK").strip().upper()
    requesting_clinician = (payload.get("requesting_clinician") or "Dr. A. Patel (Fetal Medicine)").strip()
    reporting_gms_ods = (payload.get("reporting_gms_ods") or "RQ3").strip().upper()
    reporting_gms_name = (
        payload.get("reporting_gms_name") or "Birmingham Women's and Children's NHS Foundation Trust"
    ).strip()
    sensitive_withhold = bool(payload.get("sensitive_withhold", False))
    sensitivity_reason = (payload.get("sensitivity_reason") or "").strip()

    meta_for_pdf = {
        "lab_report_id": lab_report_id,
        "source_system": source_system,
        "mother_nhs_number": mother_nhs,
        "father_nhs_number": father_nhs,
        "fetal_id": fetal_id,
        "requesting_ods": requesting_ods,
        "requesting_clinician": requesting_clinician,
        "reporting_gms_ods": reporting_gms_ods,
        "reporting_gms_name": reporting_gms_name,
        "test_code": test_code,
        "report_status": report_status,
        "replaces_report_id": replaces_report_id,
        "effective_datetime_str": effective_dt.strftime("%Y-%m-%d %H:%M %Z"),
        "clinical_summary": payload.get("clinical_summary") or "",
    }
    if not meta_for_pdf["clinical_summary"]:
        del meta_for_pdf["clinical_summary"]

    if pdf_bytes is None:
        pdf_bytes = generate_sample_fasgc_pdf(meta_for_pdf)
        pdf_filename = f"{lab_report_id}.pdf"
    elif not pdf_filename:
        pdf_filename = f"{lab_report_id}.pdf"

    mod11_ok, mod11_msg = validate_nhs_number_mod11(mother_nhs)

    submission = ReportSubmission.objects.create(
        lab_report_id=lab_report_id,
        source_system=source_system,
        intake_channel=intake_channel,
        mother_nhs_number=mother_nhs,
        father_nhs_number=father_nhs,
        fetal_id=fetal_id,
        requesting_ods=requesting_ods,
        requesting_clinician=requesting_clinician,
        reporting_gms_ods=reporting_gms_ods,
        reporting_gms_name=reporting_gms_name,
        test_code=test_code,
        report_status=report_status,
        replaces_report_id=replaces_report_id,
        effective_datetime=effective_dt,
        issued_datetime=issued_dt,
        sensitive_withhold=sensitive_withhold,
        sensitivity_reason=sensitivity_reason,
        pdf_filename=pdf_filename,
        pdf_size_bytes=len(pdf_bytes),
        nhs_mod11_valid=mod11_ok,
        pipeline_state="VALIDATION_FAILED",
    )
    submission.pdf_file.save(pdf_filename, ContentFile(pdf_bytes), save=False)

    # Step 1: Intake logged
    AuditStep.objects.create(
        submission=submission,
        step_order=1,
        stage_code="LIMS_INTAKE",
        stage_label=f"1. {source_system} Report & Metadata Intake ({intake_channel})",
        status="PASS",
        detail=(
            f"Captured {pdf_filename} ({len(pdf_bytes):,} bytes) for {test_code} ({report_status}), "
            f"Fetal ID '{fetal_id}' (Assigner ODS: {requesting_ods})."
        ),
    )

    # Step 2: Open Decision 5 — Sensitivity Gate at Source
    if sensitive_withhold:
        reason = sensitivity_reason or "Flagged sensitive / restricted in LIMS (safeguarding / IG hold)."
        suppressed_record = dirs["suppressed"] / f"{lab_report_id}_SUPPRESSED.json"
        suppressed_record.write_text(
            json.dumps(
                {
                    "lab_report_id": lab_report_id,
                    "action": "WITHHELD_AT_SOURCE_OD5",
                    "reason": reason,
                    "timestamp": issued_dt.isoformat(),
                },
                indent=2,
            )
        )
        AuditStep.objects.create(
            submission=submission,
            step_order=2,
            stage_code="SENSITIVITY_GATE_OD5",
            stage_label="2. Lab Sensitivity Suppression Gate (Open Decision 5)",
            status="BLOCK",
            detail=(
                f"WITHHELD AT SOURCE: {reason} No FHIR message or MESH payload emitted; "
                f"local IG suppression audit saved to {suppressed_record.name}."
            ),
        )
        submission.pipeline_state = "SUPPRESSED_LOCAL"
        submission.fhir_validation_summary = "Withheld prior to FHIR packaging per Open Decision 5."
        submission.save()
        return submission

    AuditStep.objects.create(
        submission=submission,
        step_order=2,
        stage_code="SENSITIVITY_GATE_OD5",
        stage_label="2. Lab Sensitivity Suppression Gate (Open Decision 5)",
        status="PASS",
        detail="No local sensitivity / safeguarding hold present. Cleared for national UGR packaging.",
    )

    # Step 3: PDF Header & Maternal NHS Modulo-11 Pre-check
    if not pdf_bytes.startswith(b"%PDF-"):
        AuditStep.objects.create(
            submission=submission,
            step_order=3,
            stage_code="PREFLIGHT_CHECK",
            stage_label="3. PDF Integrity & Maternal NHS Number Pre-check",
            status="FAIL",
            detail="Uploaded file does not have a valid %PDF- binary header. Rejected before encoding.",
        )
        submission.pipeline_state = "VALIDATION_FAILED"
        submission.fhir_validation_summary = "Invalid PDF binary header."
        submission.save()
        return submission

    AuditStep.objects.create(
        submission=submission,
        step_order=3,
        stage_code="PREFLIGHT_CHECK",
        stage_label="3. PDF Header & Maternal NHS Modulo-11 Check",
        status="PASS" if mod11_ok else "INFO",
        detail=(
            f"PDF binary header verified (%PDF-). Maternal NHS Number {mother_nhs}: {mod11_msg}"
            + (
                " (Forwarded to Core Broker to demonstrate downstream PDS OperationOutcome return per Sec 8.4.)"
                if not mod11_ok
                else ""
            )
        ),
    )

    # Step 4: Base64 PDF Encoding + HL7 FHIR R4B Message Bundle Assembly & Validation
    fhir_meta = {
        "lab_report_id": lab_report_id,
        "source_system": source_system,
        "mother_nhs_number": mother_nhs,
        "father_nhs_number": father_nhs,
        "fetal_id": fetal_id,
        "requesting_ods": requesting_ods,
        "requesting_clinician": requesting_clinician,
        "reporting_gms_ods": reporting_gms_ods,
        "reporting_gms_name": reporting_gms_name,
        "test_code": test_code,
        "report_status": report_status,
        "replaces_report_id": replaces_report_id,
        "effective_iso": effective_dt.isoformat(),
        "issued_iso": issued_dt.isoformat(),
    }

    bundle_dict, fhir_ok, fhir_summary, encoded_info = build_and_validate_fasgc_bundle(fhir_meta, pdf_bytes)
    submission.base64_size_bytes = encoded_info["b64_size"]
    submission.pdf_sha1_b64 = encoded_info["sha1_b64"]
    submission.fhir_r4_valid = fhir_ok
    submission.fhir_validation_summary = fhir_summary
    submission.fhir_bundle_json = bundle_dict

    if not fhir_ok:
        AuditStep.objects.create(
            submission=submission,
            step_order=4,
            stage_code="FHIR_R4_PACKAGE",
            stage_label="4. PDF Base64 Encoding & HL7 FHIR R4 Bundle Validation",
            status="FAIL",
            detail=fhir_summary,
        )
        submission.pipeline_state = "VALIDATION_FAILED"
        submission.save()
        return submission

    AuditStep.objects.create(
        submission=submission,
        step_order=4,
        stage_code="FHIR_R4_PACKAGE",
        stage_label="4. PDF Base64 Encoding & HL7 FHIR R4 Bundle Validation",
        status="PASS",
        detail=(
            f"Encoded {encoded_info['raw_size']:,} B PDF -> {encoded_info['b64_size']:,} B Base64 "
            f"(SHA-1: {encoded_info['sha1_b64']}). {fhir_summary}"
        ),
    )

    # Step 5: MESH Outbox Dispatch & Simulated Genomics Core Broker Processing
    mesh_msg_id = f"{issued_dt.strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:8].upper()}"
    mesh_headers = {
        "MEX-From": f"{reporting_gms_ods}HC001",
        "MEX-To": "X26OT298",
        "MEX-WorkflowID": submission.mesh_workflow_id,
        "MEX-LocalID": lab_report_id,
        "MEX-MessageID": mesh_msg_id,
        "MEX-Content-Type": "application/fhir+json",
        "MEX-FileName": f"{lab_report_id}.fhir.json",
    }
    submission.mesh_message_id = mesh_msg_id
    submission.mesh_headers_json = mesh_headers

    outbox_file = dirs["mesh_outbox"] / f"{mesh_msg_id}_{lab_report_id}.fhir.json"
    ctl_file = dirs["mesh_outbox"] / f"{mesh_msg_id}_{lab_report_id}.ctl"
    outbox_file.write_text(json.dumps(bundle_dict, indent=2))
    ctl_file.write_text(json.dumps(mesh_headers, indent=2))

    orig_msg_header_id = bundle_dict["entry"][0]["resource"]["id"]

    # Simulate Core Broker PDS Verification & UGR/NRL Store (Sec 6.3, 6.4, 8.4)
    pds_fails = (not mod11_ok) or (mother_nhs in SIMULATED_PDS_MISMATCH_NHS_NUMBERS)
    if pds_fails:
        err_reason = (
            f"Spine PDS verification failed for Maternal NHS Number '{mother_nhs}': "
            + ("Failed NHS Modulo-11 check digit." if not mod11_ok else "Record not verified / PDS mismatch (Risk R13).")
        )
        broker_ack = {
            "resourceType": "Bundle",
            "id": str(uuid.uuid4()),
            "type": "message",
            "timestamp": timezone.now().isoformat(),
            "entry": [
                {
                    "resource": {
                        "resourceType": "MessageHeader",
                        "id": str(uuid.uuid4()),
                        "eventCoding": {
                            "system": "https://fhir.nhs.uk/CodeSystem/message-events-genomics",
                            "code": "fasgc-report-ack",
                        },
                        "source": {"name": "NHS England Genomics Core Broker", "endpoint": "urn:nhs-uk:addressing:mesh:X26OT298"},
                        "response": {
                            "identifier": orig_msg_header_id,
                            "code": "fatal-error",
                        },
                    }
                },
                {
                    "resource": {
                        "resourceType": "OperationOutcome",
                        "issue": [
                            {
                                "severity": "error",
                                "code": "value",
                                "details": {
                                    "coding": [
                                        {
                                            "system": "https://fhir.nhs.uk/CodeSystem/Spine-ErrorOrWarningCode",
                                            "code": "PDS-PATIENT-NOT-VERIFIED",
                                            "display": "Maternal NHS Number failed PDS verification",
                                        }
                                    ]
                                },
                                "diagnostics": (
                                    f"{err_reason} Action required at {reporting_gms_ods}: "
                                    f"verify maternal demographics in {source_system} and resubmit."
                                ),
                                "expression": ["DiagnosticReport.subject.identifier.value"],
                            }
                        ],
                    }
                },
            ],
        }
        inbox_err = dirs["mesh_inbox"] / f"ERR_{mesh_msg_id}.fhir.json"
        inbox_err.write_text(json.dumps(broker_ack, indent=2))

        submission.broker_response_json = broker_ack
        submission.pipeline_state = "MESH_EXCEPTION"
        AuditStep.objects.create(
            submission=submission,
            step_order=5,
            stage_code="MESH_BROKER_EXCEPTION",
            stage_label="5. MESH Dispatched -> Core Broker Returned Exception (Sec 8.4)",
            status="FAIL",
            detail=(
                f"Dispatched MESH ID {mesh_msg_id}. Core Broker returned asynchronous OperationOutcome "
                f"(PDS-PATIENT-NOT-VERIFIED) to Lab MESH Inbox ({inbox_err.name})."
            ),
        )
    else:
        ugr_id = f"ugr-dr-{uuid.uuid4().hex[:10]}"
        nrl_id = f"nrl-ptr-{uuid.uuid4().hex[:10]}"
        ugr_url = f"https://api.service.nhs.uk/genomics-ugr/FHIR/R4/DiagnosticReport/{ugr_id}"
        supersede_note = (
            f" Prior report '{replaces_report_id}' marked superseded in UGR & NRL."
            if replaces_report_id
            else ""
        )
        broker_ack = {
            "resourceType": "Bundle",
            "id": str(uuid.uuid4()),
            "type": "message",
            "timestamp": timezone.now().isoformat(),
            "entry": [
                {
                    "resource": {
                        "resourceType": "MessageHeader",
                        "id": str(uuid.uuid4()),
                        "eventCoding": {
                            "system": "https://fhir.nhs.uk/CodeSystem/message-events-genomics",
                            "code": "fasgc-report-ack",
                        },
                        "source": {"name": "NHS England Genomics Core Broker", "endpoint": "urn:nhs-uk:addressing:mesh:X26OT298"},
                        "response": {
                            "identifier": orig_msg_header_id,
                            "code": "ok",
                        },
                    }
                },
                {
                    "resource": {
                        "resourceType": "OperationOutcome",
                        "issue": [
                            {
                                "severity": "information",
                                "code": "informational",
                                "diagnostics": (
                                    f"PDS verified Maternal NHS Number {mother_nhs}. Stored UGR DiagnosticReport "
                                    f"({ugr_url}) and registered NRL DocumentReference pointer ({nrl_id}).{supersede_note}"
                                ),
                            }
                        ],
                    }
                },
            ],
        }
        inbox_ack = dirs["mesh_inbox"] / f"ACK_{mesh_msg_id}.fhir.json"
        inbox_ack.write_text(json.dumps(broker_ack, indent=2))

        submission.broker_response_json = broker_ack
        submission.ugr_diagnostic_report_url = ugr_url
        submission.nrl_pointer_id = nrl_id
        submission.pipeline_state = "BROKER_ACCEPTED"
        AuditStep.objects.create(
            submission=submission,
            step_order=5,
            stage_code="MESH_BROKER_ACK",
            stage_label="5. MESH Dispatched & Core Broker Accepted (UGR + NRL)",
            status="PASS",
            detail=(
                f"Dispatched MESH ID {mesh_msg_id} ({outbox_file.name}). Core Broker verified PDS, "
                f"stored {ugr_id} in UGR PDM, and registered NRL pointer {nrl_id}.{supersede_note}"
            ),
        )

    submission.save()
    return submission
