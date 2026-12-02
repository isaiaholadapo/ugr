# GMS Lab FHIR R4 Messaging Agent — FASGC UGR Private Beta PoC

Proof of Concept for the **GMS Laboratory Producer Side** (Section 6, Steps 1–2, Option 3 of `FASGC_UGR_Solution_Design V1.0 DRAFT.docx`).

## Included Companion Document
- `docs/FASGC_UGR_Lab_Questions_and_Scoping_DRAFT.docx` — Technical & governance questions for NHS England (Scott Watson & Gail) and internal LIMS (`SHIRE` / `OPM`) discovery questions.

## Run Locally on Windows (PowerShell)
```powershell
git clone https://github.com/isaiaholadapo/ugr.git fasgc_fhir_poc
cd fasgc_fhir_poc
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 8000
```
Then open `http://127.0.0.1:8000/` in your browser.

## Run Locally on macOS / Linux
```bash
git clone https://github.com/isaiaholadapo/ugr.git fasgc_fhir_poc
cd fasgc_fhir_poc
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 8000
```
Then open `http://127.0.0.1:8000/` in your browser.

## Run Automated Tests & Folder Watcher CLI
```bash
python manage.py test
python manage.py process_lims_dropfolder --seed-sample
```
