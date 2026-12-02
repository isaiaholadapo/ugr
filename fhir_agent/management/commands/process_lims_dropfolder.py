import json
import shutil
from django.core.management.base import BaseCommand
from django.utils import timezone

from fhir_agent.services.mesh_pipeline import ensure_dropfolders, execute_lab_fhir_pipeline
from fhir_agent.services.nhs_utils import generate_sample_fasgc_pdf


def seed_sample_dropfolder_export(source_system: str = "OPM") -> str:
    """Drop a sample finalised PDF + metadata JSON export into lims_dropfolder/inbox/."""
    dirs = ensure_dropfolders()
    stamp = timezone.now().strftime("%H%M%S")
    report_id = f"BWC-{source_system}-TP416-2026-{stamp}"
    meta = {
        "lab_report_id": report_id,
        "source_system": source_system,
        "mother_nhs_number": "9434765919",
        "father_nhs_number": "9434765870",
        "fetal_id": f"RQ3-FMU-2026-{stamp}",
        "requesting_ods": "RQ3",
        "requesting_clinician": "Dr. S. Mahmood (Consultant in Fetal Medicine)",
        "reporting_gms_ods": "RQ3",
        "reporting_gms_name": "Birmingham Women's and Children's NHS Foundation Trust",
        "test_code": "TP416",
        "report_status": "final",
        "effective_datetime": timezone.now().isoformat(),
        "sensitive_withhold": False,
    }
    pdf_bytes = generate_sample_fasgc_pdf({**meta, "effective_datetime_str": timezone.now().strftime("%Y-%m-%d %H:%M")})
    # Atomic write via .tmp rename
    tmp_pdf = dirs["inbox"] / f".{report_id}.pdf.tmp"
    final_pdf = dirs["inbox"] / f"{report_id}.pdf"
    tmp_pdf.write_bytes(pdf_bytes)
    tmp_pdf.rename(final_pdf)

    meta_file = dirs["inbox"] / f"{report_id}.meta.json"
    meta_file.write_text(json.dumps(meta, indent=2))
    return report_id


def process_inbox_once() -> list:
    """Atomically move ready (.pdf + .meta.json) pairs from inbox/ -> processing/ and run FHIR MESH pipeline."""
    dirs = ensure_dropfolders()
    processed = []
    for meta_path in sorted(dirs["inbox"].glob("*.meta.json")):
        stem = meta_path.name[: -len(".meta.json")]
        pdf_path = dirs["inbox"] / f"{stem}.pdf"
        if not pdf_path.exists():
            continue

        # Transactional move into processing/ (Section 6.2 Option 3, Word p. 28)
        proc_meta = dirs["processing"] / meta_path.name
        proc_pdf = dirs["processing"] / pdf_path.name
        shutil.move(str(meta_path), str(proc_meta))
        shutil.move(str(pdf_path), str(proc_pdf))

        payload = json.loads(proc_meta.read_text())
        pdf_bytes = proc_pdf.read_bytes()
        sub = execute_lab_fhir_pipeline(
            payload=payload,
            pdf_bytes=pdf_bytes,
            pdf_filename=proc_pdf.name,
            intake_channel="Watched Folder (Option 3)",
        )
        proc_meta.unlink(missing_ok=True)
        proc_pdf.unlink(missing_ok=True)
        processed.append(sub)
    return processed


class Command(BaseCommand):
    help = "Poll lims_dropfolder/inbox/, package finalised R21/TP416/TP260 PDFs into FHIR R4 Messages, and dispatch to MESH."

    def add_arguments(self, parser):
        parser.add_argument(
            "--seed-sample",
            action="store_true",
            help="Seed a sample OPM/SHIRE finalised PDF + metadata into inbox/ before polling.",
        )

    def handle(self, *args, **options):
        if options["seed_sample"]:
            rid = seed_sample_dropfolder_export()
            self.stdout.write(self.style.NOTICE(f"Seeded sample export {rid} into lims_dropfolder/inbox/"))
        results = process_inbox_once()
        self.stdout.write(
            self.style.SUCCESS(f"Processed {len(results)} report(s): {[r.lab_report_id for r in results]}")
        )
