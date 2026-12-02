import base64
import copy
import hashlib
import uuid
from typing import Dict, Tuple
from fhir.resources.R4B.bundle import Bundle

TEST_DIRECTORY_LABELS = {
    "R21": "Fetal anomalies with a genetic cause (R21)",
    "TP416": "Fetal anomaly with suspected genomic cause (TP416)",
    "TP260": "Rapid prenatal genomic testing (TP260)",
}


def encode_pdf_for_fhir(pdf_bytes: bytes) -> Dict[str, object]:
    """Base64-encode PDF bytes and compute raw byte size + Base64 SHA-1 hash for FHIR Attachment."""
    b64_str = base64.b64encode(pdf_bytes).decode("ascii")
    sha1_b64 = base64.b64encode(hashlib.sha1(pdf_bytes).digest()).decode("ascii")
    return {
        "data": b64_str,
        "raw_size": len(pdf_bytes),
        "b64_size": len(b64_str),
        "sha1_b64": sha1_b64,
    }


def build_and_validate_fasgc_bundle(meta: dict, pdf_bytes: bytes) -> Tuple[dict, bool, str, dict]:
    """
    Assemble an HL7 FHIR R4 Message Bundle (MessageHeader + DiagnosticReport + Patient + ServiceRequest)
    carrying the Base64-encoded PDF inside DiagnosticReport.presentedForm[0], aligned with Appendix E
    of FASGC_UGR_Solution_Design V1.0 DRAFT.docx, and validate against fhir.resources R4B schemas.
    """
    encoded = encode_pdf_for_fhir(pdf_bytes)

    bundle_id = str(uuid.uuid4())
    msg_header_id = str(uuid.uuid4())
    report_id = str(uuid.uuid4())
    patient_id = str(uuid.uuid4())
    service_req_id = str(uuid.uuid4())

    test_code = meta["test_code"]
    test_display = TEST_DIRECTORY_LABELS.get(test_code, test_code)

    extensions = [
        {
            "url": "https://fhir.nhs.uk/StructureDefinition/Extension-FASGC-FetalIdentifier",
            "valueIdentifier": {
                "system": "https://fhir.nhs.uk/Id/local-fetal-id",
                "value": meta["fetal_id"],
                "assigner": {
                    "identifier": {
                        "system": "https://fhir.nhs.uk/Id/ods-organization-code",
                        "value": meta["requesting_ods"],
                    },
                    "display": f"Requesting Clinical Service ({meta['requesting_ods']})",
                },
            },
        },
        {
            "url": "https://fhir.nhs.uk/StructureDefinition/Extension-FASGC-TestDirectoryCode",
            "valueCodeableConcept": {
                "coding": [
                    {
                        "system": "https://fhir.nhs.uk/CodeSystem/NationalGenomicTestDirectory",
                        "code": test_code,
                        "display": test_display,
                    }
                ]
            },
        },
    ]

    if meta.get("replaces_report_id"):
        extensions.append(
            {
                "url": "https://fhir.nhs.uk/StructureDefinition/Extension-FASGC-ReplacesReport",
                "valueIdentifier": {
                    "system": "https://fhir.nhs.uk/Id/fasgc-report-id",
                    "value": meta["replaces_report_id"],
                },
            }
        )

    bundle_dict = {
        "resourceType": "Bundle",
        "id": bundle_id,
        "meta": {
            "lastUpdated": meta["issued_iso"],
            "profile": ["https://fhir.nhs.uk/StructureDefinition/NHSDigital-Bundle-FHIRMessage"],
        },
        "type": "message",
        "timestamp": meta["issued_iso"],
        "entry": [
            {
                "fullUrl": f"urn:uuid:{msg_header_id}",
                "resource": {
                    "resourceType": "MessageHeader",
                    "id": msg_header_id,
                    "eventCoding": {
                        "system": "https://fhir.nhs.uk/CodeSystem/message-events-genomics",
                        "code": "fasgc-report-publish",
                        "display": "FASGC Prenatal Trio Genomic Report Submission",
                    },
                    "destination": [
                        {
                            "name": "NHS England Genomics Core Broker",
                            "endpoint": "urn:nhs-uk:addressing:mesh:X26OT298",
                        }
                    ],
                    "sender": {
                        "identifier": {
                            "system": "https://fhir.nhs.uk/Id/ods-organization-code",
                            "value": meta["reporting_gms_ods"],
                        },
                        "display": meta["reporting_gms_name"],
                    },
                    "source": {
                        "name": f"GMS Lab FHIR R4 Agent ({meta['source_system']})",
                        "software": f"{meta['source_system']} -> Django FHIR R4 Packager",
                        "version": "0.1.0-poc",
                        "endpoint": f"urn:nhs-uk:addressing:ods:{meta['reporting_gms_ods']}",
                    },
                    "focus": [{"reference": f"urn:uuid:{report_id}"}],
                },
            },
            {
                "fullUrl": f"urn:uuid:{report_id}",
                "resource": {
                    "resourceType": "DiagnosticReport",
                    "id": report_id,
                    "meta": {
                        "profile": [
                            "https://fhir.nhs.uk/StructureDefinition/NHSDigital-DiagnosticReport-Genomics"
                        ]
                    },
                    "extension": extensions,
                    "identifier": [
                        {
                            "system": "https://fhir.nhs.uk/Id/fasgc-report-id",
                            "value": meta["lab_report_id"],
                        }
                    ],
                    "basedOn": [{"reference": f"urn:uuid:{service_req_id}", "display": f"FASGC {test_code} Order"}],
                    "status": meta["report_status"],
                    "category": [
                        {
                            "coding": [
                                {
                                    "system": "http://terminology.hl7.org/CodeSystem/v2-0074",
                                    "code": "GE",
                                    "display": "Genetics",
                                }
                            ]
                        }
                    ],
                    "code": {
                        "coding": [
                            {
                                "system": "http://snomed.info/sct",
                                "code": "405825005",
                                "display": "Molecular genetic test",
                            }
                        ],
                        "text": "Fetal Anomaly with a Suspected Genomic Cause (FASGC) trio report",
                    },
                    "subject": {
                        "reference": f"urn:uuid:{patient_id}",
                        "identifier": {
                            "system": "https://fhir.nhs.uk/Id/nhs-number",
                            "value": meta["mother_nhs_number"],
                        },
                    },
                    "effectiveDateTime": meta["effective_iso"],
                    "issued": meta["issued_iso"],
                    "performer": [
                        {
                            "identifier": {
                                "system": "https://fhir.nhs.uk/Id/ods-organization-code",
                                "value": meta["reporting_gms_ods"],
                            },
                            "display": meta["reporting_gms_name"],
                        }
                    ],
                    "resultsInterpreter": [{"display": meta["requesting_clinician"]}],
                    "presentedForm": [
                        {
                            "contentType": "application/pdf",
                            "data": encoded["data"],
                            "size": encoded["raw_size"],
                            "hash": encoded["sha1_b64"],
                            "title": f"FASGC trio report ({meta['lab_report_id']}) — {meta['report_status']}",
                            "creation": meta["effective_iso"],
                        }
                    ],
                },
            },
            {
                "fullUrl": f"urn:uuid:{patient_id}",
                "resource": {
                    "resourceType": "Patient",
                    "id": patient_id,
                    "identifier": [
                        {
                            "system": "https://fhir.nhs.uk/Id/nhs-number",
                            "value": meta["mother_nhs_number"],
                        }
                    ],
                },
            },
            {
                "fullUrl": f"urn:uuid:{service_req_id}",
                "resource": {
                    "resourceType": "ServiceRequest",
                    "id": service_req_id,
                    "status": "active",
                    "intent": "order",
                    "code": {
                        "coding": [
                            {
                                "system": "https://fhir.nhs.uk/CodeSystem/NationalGenomicTestDirectory",
                                "code": test_code,
                                "display": test_display,
                            }
                        ]
                    },
                    "subject": {"reference": f"urn:uuid:{patient_id}"},
                    "requester": {
                        "identifier": {
                            "system": "https://fhir.nhs.uk/Id/ods-organization-code",
                            "value": meta["requesting_ods"],
                        },
                        "display": meta["requesting_clinician"],
                    },
                },
            },
        ],
    }

    try:
        validated = Bundle.model_validate(bundle_dict)
        entry_types = [e.resource.get_resource_type() for e in validated.entry]
        summary = (
            f"HL7 FHIR R4B Bundle validated via fhir.resources ({len(entry_types)} entries: "
            + " -> ".join(entry_types)
            + ")."
        )
        return bundle_dict, True, summary, encoded
    except Exception as exc:
        return bundle_dict, False, f"FHIR R4B schema error: {exc}", encoded


def decode_and_verify_pdf_from_bundle(bundle_dict: dict) -> dict:
    """
    Round-trip proof: extract DiagnosticReport.presentedForm[0].data from the FHIR Bundle JSON,
    Base64-decode it back into raw PDF bytes, and verify byte size + SHA-1 integrity hash.
    """
    diag_entry = next(
        (
            e["resource"]
            for e in bundle_dict.get("entry", [])
            if e.get("resource", {}).get("resourceType") == "DiagnosticReport"
        ),
        None,
    )
    if not diag_entry or not diag_entry.get("presentedForm"):
        raise ValueError("No DiagnosticReport.presentedForm attachment found in FHIR Bundle.")

    attachment = diag_entry["presentedForm"][0]
    b64_data = attachment["data"]
    expected_hash = attachment.get("hash", "")
    expected_size = attachment.get("size", 0)

    decoded_bytes = base64.b64decode(b64_data.encode("ascii"), validate=True)
    actual_hash = base64.b64encode(hashlib.sha1(decoded_bytes).digest()).decode("ascii")
    actual_size = len(decoded_bytes)
    is_pdf_magic = decoded_bytes.startswith(b"%PDF-")

    return {
        "pdf_bytes": decoded_bytes,
        "expected_hash": expected_hash,
        "actual_hash": actual_hash,
        "hash_match": expected_hash == actual_hash,
        "expected_size": expected_size,
        "actual_size": actual_size,
        "size_match": expected_size == actual_size,
        "is_pdf_header_valid": is_pdf_magic,
        "verified": (expected_hash == actual_hash) and (expected_size == actual_size) and is_pdf_magic,
    }


def make_display_bundle(bundle_dict: dict) -> dict:
    """Return a copy of the FHIR Bundle with the long Base64 PDF truncated for readable inspection."""
    preview = copy.deepcopy(bundle_dict)
    for entry in preview.get("entry", []):
        res = entry.get("resource", {})
        if res.get("resourceType") == "DiagnosticReport":
            for form in res.get("presentedForm", []):
                raw_b64 = form.get("data", "")
                if len(raw_b64) > 140:
                    form["data"] = (
                        f"{raw_b64[:96]} ... [TRUNCATED FOR PREVIEW — {len(raw_b64):,} Base64 chars total; "
                        f"click 'Download Full FHIR Bundle (.json)' for full payload]"
                    )
    return preview
