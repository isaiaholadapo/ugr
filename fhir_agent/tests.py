from django.core.management import call_command
from django.test import Client, TestCase
from fhir_agent.models import ReportSubmission
from fhir_agent.services.fhir_builder import decode_and_verify_pdf_from_bundle
from fhir_agent.services.mesh_pipeline import execute_lab_fhir_pipeline
from fhir_agent.services.nhs_utils import validate_nhs_number_mod11


class LabFhirMessagingAgentTests(TestCase):
    def test_nhs_number_modulo11_validation(self):
        ok, _ = validate_nhs_number_mod11("9434765919")
        self.assertTrue(ok)
        bad, _ = validate_nhs_number_mod11("9990000000")
        self.assertFalse(bad)

    def test_happy_path_fhir_bundle_and_pdf_roundtrip(self):
        sub = execute_lab_fhir_pipeline(
            payload={
                "lab_report_id": "TEST-R21-001",
                "source_system": "SHIRE",
                "mother_nhs_number": "9434765919",
                "fetal_id": "RRK-FMU-001",
                "requesting_ods": "RRK",
                "requesting_clinician": "Dr. Test",
                "test_code": "R21",
                "report_status": "final",
                "sensitive_withhold": False,
            }
        )
        self.assertEqual(sub.pipeline_state, "BROKER_ACCEPTED")
        self.assertTrue(sub.fhir_r4_valid)
        self.assertIsNotNone(sub.fhir_bundle_json)
        self.assertEqual(sub.fhir_bundle_json["entry"][0]["resource"]["resourceType"], "MessageHeader")
        self.assertEqual(sub.fhir_bundle_json["entry"][1]["resource"]["resourceType"], "DiagnosticReport")

        rt = decode_and_verify_pdf_from_bundle(sub.fhir_bundle_json)
        self.assertTrue(rt["verified"])
        self.assertEqual(rt["actual_size"], sub.pdf_size_bytes)

    def test_od5_sensitivity_gate_blocks_outbound_mesh(self):
        sub = execute_lab_fhir_pipeline(
            payload={
                "lab_report_id": "TEST-OD5-HOLD",
                "source_system": "OPM",
                "mother_nhs_number": "9434765919",
                "fetal_id": "RQ3-FMU-002",
                "requesting_ods": "RQ3",
                "requesting_clinician": "Dr. Test",
                "test_code": "TP416",
                "report_status": "final",
                "sensitive_withhold": True,
                "sensitivity_reason": "Safeguarding hold",
            }
        )
        self.assertEqual(sub.pipeline_state, "SUPPRESSED_LOCAL")
        self.assertIsNone(sub.fhir_bundle_json)
        self.assertEqual(sub.mesh_message_id, "")

    def test_pds_mismatch_returns_mesh_operation_outcome(self):
        sub = execute_lab_fhir_pipeline(
            payload={
                "lab_report_id": "TEST-PDS-ERR",
                "source_system": "SHIRE",
                "mother_nhs_number": "9990000000",
                "fetal_id": "RRK-FMU-003",
                "requesting_ods": "RRK",
                "requesting_clinician": "Dr. Test",
                "test_code": "R21",
                "report_status": "final",
            }
        )
        self.assertEqual(sub.pipeline_state, "MESH_EXCEPTION")
        self.assertEqual(
            sub.broker_response_json["entry"][0]["resource"]["response"]["code"],
            "fatal-error",
        )
        self.assertEqual(
            sub.broker_response_json["entry"][1]["resource"]["resourceType"],
            "OperationOutcome",
        )

    def test_dropfolder_command_and_workspace_views(self):
        call_command("process_lims_dropfolder", "--seed-sample")
        self.assertEqual(ReportSubmission.objects.count(), 1)
        sub = ReportSubmission.objects.first()

        client = Client()
        r_home = client.get("/")
        self.assertEqual(r_home.status_code, 200)

        r_pdf = client.get(f"/submissions/{sub.id}/decoded-pdf/")
        self.assertEqual(r_pdf.status_code, 200)
        self.assertEqual(r_pdf["Content-Type"], "application/pdf")
        self.assertTrue(r_pdf.content.startswith(b"%PDF-"))
