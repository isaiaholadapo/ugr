# Step-by-Step Manager Demo Tutorial: GMS Lab FHIR R4 Messaging PoC

This guide walks you through starting, explaining, and demonstrating the **FASGC – UGR Lab FHIR R4 Messaging Agent** Proof of Concept on **your own Oracle VirtualBox Ubuntu VM** today.

---

## 1. Pre-Demo Setup (5 Minutes Before Your Meeting)

Run these commands inside your **Ubuntu VM terminal** where you cloned `https://github.com/isaiaholadapo/ugr.git`:

```bash
cd ~/ugr
source .venv/bin/activate
python manage.py migrate
python manage.py runserver 0.0.0.0:8000
```

*(Optional — only if you want to show Django's built-in database admin screen during the call: open a second terminal, activate `.venv`, and run `python manage.py createsuperuser`.)*

### URLs to Visit on Your Own Ubuntu VM

> [!IMPORTANT]
> Open these URLs **inside the web browser running on your Ubuntu VM** after starting `python manage.py runserver 0.0.0.0:8000` in your Ubuntu terminal. *(If you want to open them from your Windows host browser outside VirtualBox, add a VirtualBox Port Forwarding rule mapping Host TCP `8000` → Guest TCP `8000`.)*

| URL (on Your Local Ubuntu VM) | Purpose During Demo |
| :--- | :--- |
| `http://127.0.0.1:8000/` | **Main Demo Screen** — Intake form, 1-click presets, 5-stage audit trace, and 4 inspector tabs |
| `http://127.0.0.1:8000/?tab=questions` | **Scoping Questions View** — Jumps straight to NHS England (`E1–E8`) & LIMS (`I1–I5`) questions |
| `http://127.0.0.1:8000/download-questions-docx/` | **Downloads the Word Document** (`FASGC_UGR_Lab_Questions_and_Scoping_DRAFT.docx`) |
| `http://127.0.0.1:8000/api/submissions/` | **REST API JSON Feed** — Shows structured API output of all processed lab submissions |
| `http://127.0.0.1:8000/admin/` | **Django Admin** *(optional)* — Raw database view of `ReportSubmission` and `AuditStep` tables |

---

## 2. How the System Works (30-Second Opening Explanation)

Start your demo by framing **what we own vs what NHS England owns** in Scott Watson's design (`Section 6, Steps 1–2, Word pp. 25–28`):

```mermaid
flowchart LR
    A["SHIRE / OPM<br/>(Signed-off R21 PDF + Metadata)"] --> B["Django FHIR R4 Agent (Our PoC)<br/>1. OD5 Sensitivity Gate<br/>2. NHS Mod-11 & PDF Check<br/>3. Base64 PDF + SHA-1 Hash<br/>4. FHIR R4 Bundle Validation"]
    B --> C["NHS MESH Outbox<br/>Single .fhir.json File"]
    C --> D["NHS England Core Broker<br/>PDS Lookup • UGR Store • NRL Pointer"]
    D -. "Async OperationOutcome<br/>(ACK or PDS Error)" .-> B
```

**What to say to your manager:**
> *"Rather than writing a throwaway CSV exporter, this lightweight Django agent shows how we can implement **Option 3 (Agent-mediated push to Core Broker over MESH)** using proper **HL7 FHIR R4 Messaging**. It takes a finalised R21 (`TP416`/`TP260`) PDF and metadata from SHIRE or OPM, Base64-encodes the PDF inside a single validated FHIR `Bundle`, and hands it over MESH—while leaving Spine PDS checks, UGR writes, and NRL pointers to NHS England's Core Broker."*

---

## 3. Step-by-Step Click-Through Script (6–8 Minutes)

### Step 1: Show How PDF Encoding in a FHIR Message Works (~2 mins)
*Directly answers your manager's question about how a PDF gets encoded into a FHIR message.*

1. Visit `http://127.0.0.1:8000/` in your Ubuntu browser.
2. On the left under **1-Click Manager Demo Scenarios**, click **`1. Standard R21 Final`**, *(optionally attach any sample `.pdf` file in the file picker, or leave it blank to auto-generate a synthetic NHS Trio Genomic Report PDF)*, then click the green button **`Encode PDF, Validate FHIR R4 Bundle & Push via MESH`**.
3. Point to the **4 Telemetry Cards** at the top of the right-hand Inspector:
   - **Raw Trio PDF Size vs Base64 Payload Size:** Point out that Base64 encoding only adds **+33.3% overhead** (a few kilobytes—less than **0.01%** of NHS MESH's 100 MB limit).
   - **Attachment SHA-1 Digest:** Computed before encoding so the Core Broker can verify zero corruption.
   - **HL7 FHIR R4B Schema (`VALIDATED`):** Checked automatically against official HL7 FHIR R4 schemas using Python's `fhir.resources` library.
4. On **Tab 1 (`1. FHIR R4 Message Bundle (.json)`)**, scroll gently through the JSON:
   - Show `entry[0]`: **`MessageHeader`** (identifies our lab `RQ3` as sender and Genomics Core Broker as destination).
   - Show `entry[1]`: **`DiagnosticReport`** (holds Mother's NHS Number, Local Fetal ID + Referrer ODS, Test Code `R21`, clinical vs issued timestamps, and `presentedForm[0].data` holding the Base64 PDF).
5. Click **Tab 2 (`2. Base64 -> PDF Round-Trip Proof`)**:
   - Point to the green verification banner and the embedded PDF viewer below it.
   - **Talking point:** *"This tab pulls the Base64 text back out of the stored FHIR JSON, decodes it into binary bytes on the fly, verifies the SHA-1 hash matches byte-for-byte, and renders the reconstructed PDF—proving nothing is lost or altered."*

---

### Step 2: Show the Automated Watched-Folder Pickup — Option 3 (~1 min)
*Demonstrates Word page 28 ("Agent-mediated push to Core Broker") where lab staff/LIMS simply drop files into a folder.*

1. Look at the **top strip** (`Option 3 Watched Folder (lims_dropfolder/)`).
2. Select **`OPM Export (.pdf + .meta.json)`** (or `SHIRE Export`) in the dropdown and click **`Drop File & Run Folder Agent`**.
3. Watch the counters (`MESH Outbox`, `MESH Return Inbox`) increment and the new `BWC-OPM-TP416-...` record open in the Inspector.
4. **Talking point:** *"Whether we pull from OPM or SHIRE, the agent uses an atomic folder move (`inbox/` → `processing/` → `mesh_outbox/`) so half-written PDFs can never be transmitted."*

---

### Step 3: Show Report Amendments & Supersession (~1 min)
*Covers Section 6.3 — post-MDT amended reports replacing an earlier report.*

1. Click **`2. Amended Supersession`** in the left-hand presets.
2. Point out that **Report Version / Status** switches to `amended` and **Superseded Lab Report ID** automatically populates with the previous report's ID.
3. Click **`Encode PDF, Validate FHIR R4 Bundle & Push via MESH`**.
4. In **Tab 1**, show `status: "amended"` and the `Extension-FASGC-ReplacesReport` extension linking back to the original report.

---

### Step 4: Show Local Sensitivity Suppression — Open Decision 5 (~1 min)
*Covers Risk R6 & Open Decision 5 — NHS England has NO national sensitivity filter and relies 100% on labs withholding sensitive reports at source.*

1. Click **`3. Sensitivity Hold (OD5)`** in the presets (ticks *"Withhold from UGR — Sensitivity / Safeguarding Flag"*).
2. Click **`Encode PDF, Validate FHIR R4 Bundle & Push via MESH`**.
3. Point to the amber **`BLOCK`** badge on Step 2 of the Execution Trace and the `OD5 Suppressed Local` counter at the top.
4. **Talking point:** *"Because Scott's design confirms there is no sensitivity filter at UGR or NRL, our agent checks a sensitivity hold flag first. Sensitive cases are logged locally for IG audit and never packaged into FHIR or sent to MESH."*

---

### Step 5: Show Downstream PDS Error Handling over MESH — Section 8.4 (~1 min)
*Covers Risk R13 & Section 8.4 — how the lab finds out if Spine PDS rejects a Mother's NHS Number asynchronously.*

1. Click **`4. PDS Failure (Sec 8.4)`** (loads unverified/invalid NHS number `9990000000`) and submit.
2. Notice it automatically opens **Tab 3 (`3. MESH Envelope & Core Broker Outcome`)**.
3. Show the top box (**Outbound `.ctl` MESH Control Headers**) and the bottom box (**Inbound Core Broker `OperationOutcome`** with `code: "fatal-error"` and `PDS-PATIENT-NOT-VERIFIED`).
4. **Talking point:** *"Because MESH is asynchronous, Section 8.4 says the Core Broker returns errors to our MESH inbox. Here we model receiving a structured FHIR `OperationOutcome` tied back to our original `MessageHeader.id` so lab staff get a clear error without needing national logs."*

---

### Step 6: Close with the "Intelligent Questions" Document (~2 mins)
*Delivers exactly what your manager asked for to take back to Gail, Scott Watson, and Gaz.*

1. Click **Tab 4 (`4. Questions for NHS England & LIMS`)**—or click **`Download Questions (.docx)`** in the top-right header to open the Word file alongside Scott Watson's draft.
2. Highlight the **#1 strategic catch (`Question E1`)**:
   > *"In Section 6.2 Option 3 and Section 6.3.1, Scott's draft currently assumes labs send a raw PDF + CSV/YAML sidecar and don't produce FHIR. With this PoC, we can go back to Scott and Gail and ask: **Can the Core Broker accept this single self-contained FHIR R4 Message Bundle over MESH instead?** It avoids throwaway CSV work for us AND eliminates two-file PDF+CSV pairing bugs on MESH for them."*
3. Highlight **`Question I1` (for Gaz)**: confirming whether all 8 mandatory fields come cleanly out of **SHIRE**, **OPM**, or an OPM PDF + SHIRE metadata lookup.

---

## 4. Quick Answers to Likely Questions in the Room

- **"Is this throwaway code?"**  
  No—the FHIR R4 `Bundle` builder (`fhir_agent/services/fhir_builder.py`), NHS Modulo-11 check, sensitivity gate, and watched-folder runner are modular Python services. Swapping the simulated `mesh_outbox/` folder for NHS Digital's `mesh-client` is a small transport adapter change once funding is confirmed.
- **"What if the PDF is large (e.g. 2–5 MB)?"**  
  Base64 adds ~33% (a 3 MB PDF becomes ~4 MB in JSON). NHS MESH supports messages up to **100 MB**, so prenatal trio PDFs have massive headroom.
- **"Can I test it with a real anonymised SHIRE or OPM PDF right now?"**  
  Yes—use the **`Trio Report PDF`** file upload input on the left form, pick any `.pdf` on disk, submit, and verify it in **Tab 2 (`Base64 -> PDF Round-Trip Proof`)**.
