# 🧬 BioVault — Clinical Document Intelligence Platform

> **Hackathon Demo:** [▶ Watch the live demo](https://drive.google.com/file/d/1UX6HUcrk85VhRrn2kAICdKIS4PzJjuKE/view?usp=sharing)

---

## The Problem

**Every year, medication errors kill hundreds of thousands of patients worldwide.** In emerging markets like Bangladesh, India, and sub-Saharan Africa, hospitals generate millions of handwritten clinical records daily. A chemotherapy nurse misreading **80mg vs 90mg of Daunorubicin** in a handwritten AML chart isn't a hypothetical — it's fatal.

The chart you see in our demo is **real.** It's from the Oncology Unit of Delta Hospital Ltd., Bangladesh — a patient undergoing the 3+7 protocol for Acute Myeloid Leukemia. Our AI caught a dose inconsistency on Day 3 that a tired nurse at shift change might not.

---

## What BioVault Does

BioVault reads the handwriting that kills patients — turning illegible chemo charts from emerging market hospitals into validated, ICD-10 coded, FHIR-structured clinical data before a nurse makes a fatal dosing error.
BioVault is a clinical document intelligence platform that:

1. **Extracts** structured data from handwritten chemotherapy charts using multimodal AI vision
2. **Standardizes** drug names, maps ICD-10 codes, and normalizes dose records
3. **Safety-validates** the output with 5 deterministic clinical checks
4. **Outputs** FHIR R4-compliant JSON ready for EHR integration
5. **Streams** every step live to clinicians via a real-time dashboard

---

## Live Demo

[![BioVault Demo](https://img.shields.io/badge/▶%20Watch%20Demo-Google%20Drive-blue?style=for-the-badge)](https://drive.google.com/file/d/1UX6HUcrk85VhRrn2kAICdKIS4PzJjuKE/view?usp=sharing)

**Input:** A photo of a handwritten chemotherapy chart  
**Output (in ~60 seconds):**
- Structured JSON extraction of all 4 treatment cycles
- ICD-10 code: `C92.00` (Acute myeloblastic leukemia, without maturation)
- ⚠️ **HIGH severity flag**: Daunorubicin dose drop from 90mg → 80mg on Day 3 (11% reduction — clinically significant)
- FHIR R4 Bundle with 9 resources (Patient, Condition, 7× MedicationAdministration)
- 4/5 safety checks passed

---

## Architecture

```
📸 Handwritten Chart Photo
         │
         ▼
┌─────────────────────────┐
│   MiniMax Vision AI     │  MiniMax-Text-01 via native API
│   (OCR + Extraction)    │  Base64 image → structured JSON
│                         │  Confidence scores per field
└──────────┬──────────────┘
           │  ~27 seconds
           ▼
┌─────────────────────────┐
│   AWS Bedrock           │  Claude-3-Haiku (us-west-2)
│   Standardization Agent │  → ICD-10 mapping
│   ↓ fallback ↓          │  → Drug name normalization
│   MiniMax-M2.5          │  → Dose variance detection
└──────────┬──────────────┘
           │  ~25 seconds
           ▼
┌─────────────────────────┐
│   FHIR R4 Builder       │  HL7-compliant Bundle
│                         │  Patient PII → SHA-256 hash
└──────────┬──────────────┘
           │
           ▼
┌─────────────────────────┐
│   Safety Validator      │  5 deterministic checks
│   (Pure Python)         │  No LLM — 100% reliable
└──────────┬──────────────┘
           │
           ▼
   SSE Stream → Next.js UI + CopilotKit AI Chat
```

---

## Technology Stack & Integrations

### 🤖 MiniMax AI (Primary Vision + Reasoning)
- **Model**: `MiniMax-Text-01` for image understanding (native `/v1/text/chatcompletion_v2` API)
- **Model**: `MiniMax-M2.5` for clinical standardization (OpenAI-compatible endpoint)
- **Why MiniMax**: Exceptional multimodal performance on low-quality handwritten documents; supports base64 image input with fine-grained confidence scoring
- **Files**: `backend/agents/minimax_agent.py`, `backend/agents/bedrock_agent.py` (fallback)

### ☁️ AWS Bedrock (Standardization Agent)
- **Model**: `anthropic.claude-3-haiku-20240307-v1:0` (us-west-2)
- **Purpose**: ICD-10 coding, drug name normalization, dose variance analysis
- **Resilience**: Automatic fallback to MiniMax-M2.5 if Bedrock is unavailable
- **SDK**: `boto3` with session token support for temporary credentials
- **Files**: `backend/agents/bedrock_agent.py`

### 🐕 Datadog LLM Observability
- **SDK**: `ddtrace` with `LLMObs` agentless mode (no Agent daemon required)
- **Tracked per LLM call**: model name, input/output tokens, latency ms, success/error
- **Tagged**: `service=biovault`, `env=hackathon`, `agent_name`, `document_type`
- **Site**: `us5.datadoghq.com`
- **Files**: `backend/utils/datadog_tracer.py`

### 🤝 CopilotKit (AI Clinical Assistant)
- **Runtime**: Self-hosted via Next.js App Router (`/api/copilotkit`)
- **LLM Backend**: MiniMax-M2.5 via OpenAI-compatible adapter
- **Registered Actions**: `explain_findings` — explains dose variance, ICD-10, validation results in plain language
- **Readable Context**: Live pipeline output streamed into the AI's context window
- **Files**: `frontend/app/api/copilotkit/route.ts`, `frontend/app/page.tsx`

### 🏥 FHIR R4 (Healthcare Interoperability)
- **Bundle type**: `collection` with Patient, Condition, MedicationAdministration resources
- **De-identification**: Patient name → `SHA-256(name + reg_number)` → `PAT-XXXXXXXXXXXX`
- **Standards**: HL7 FHIR R4, ICD-10-CM, SNOMED CT (route codes), UCUM (dose units), RxNorm (drug codes)
- **Files**: `backend/utils/fhir_builder.py`

---

## Safety Validation (5 Checks)

| # | Check | How it Works |
|---|-------|-------------|
| 1 | **PII De-identification** | Patient name present in raw → hashed in FHIR output. No name leak. |
| 2 | **ICD-10 Code Validity** | Regex: `[A-Z][0-9]{2}(\.[0-9A-Z]{1,4})?` — structural + format validation |
| 3 | **Dose Consistency** | Same drug >10% variance across cycles → HIGH severity flag |
| 4 | **FHIR R4 Schema** | Bundle must have Patient + Medication resources with required fields |
| 5 | **Drug Standardization** | No known misspellings (`cytosare`, `dauno`, etc.) in standardized output |

---

## What the AI Found in the Demo

From the real chemotherapy chart:

```
⚠️  HIGH SAFETY FLAG
Category: DOSE_VARIANCE
Drug: Daunorubicin
C1D1: 90mg | C1D2: 80mg | C1D3: 80mg
Variance: 11.1% (threshold: 10%)
Note: Reduction from protocol dose warrants clinical clarification —
      intentional toxicity adjustment or documentation error?
```

This is the exact kind of catch that prevents fatal medication errors.

---

## Project Structure

```
bioVault/
├── .env                          # Secrets (never committed)
├── .gitignore
├── README.md
├── backend/
│   ├── main.py                   # FastAPI + SSE streaming pipeline
│   ├── agents/
│   │   ├── minimax_agent.py      # MiniMax-Text-01 vision extraction
│   │   ├── bedrock_agent.py      # Bedrock + MiniMax-M2.5 fallback
│   │   └── validator.py          # 5 deterministic safety checks
│   └── utils/
│       ├── datadog_tracer.py     # Datadog LLM Observability
│       └── fhir_builder.py       # FHIR R4 Bundle builder
└── frontend/
    ├── app/
    │   ├── layout.tsx            # CopilotKit provider
    │   ├── page.tsx              # Dark-themed clinical dashboard
    │   └── api/copilotkit/
    │       └── route.ts          # CopilotKit runtime (MiniMax-M2.5)
    └── hooks/
        └── useProcessDocument.ts # SSE streaming React hook
```

---

## Running Locally

### Prerequisites
- Python 3.9+, Node.js 18+
- MiniMax API key ([platform.minimax.io](https://platform.minimax.io))
- AWS credentials with Bedrock access (us-west-2) — optional, MiniMax fallback built in
- Datadog account on us5.datadoghq.com — optional, degrades gracefully

### 1. Configure environment

```bash
cp .env.example .env
# Fill in: MINIMAX_API_KEY, AWS credentials, DD_API_KEY
```

### 2. Backend

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install fastapi uvicorn python-multipart pillow boto3 \
  httpx python-dotenv ddtrace datadog openai requests

uvicorn backend.main:app --reload --port 8000
# → http://localhost:8000/api/health
```

### 3. Frontend

```bash
cd frontend
npm install
npm run dev
# → http://localhost:3000
```

### 4. Upload a chart image and click "Process Document"

The pipeline streams live progress. Total time: ~60 seconds.

---

## API Reference

### `POST /api/process`
Accepts a multipart image upload. Returns a `text/event-stream` SSE with events:

| Event `step` | `status` | Description |
|---|---|---|
| `extracting` | `running` / `complete` | MiniMax vision extraction |
| `standardizing` | `running` / `complete` / `flag` | Bedrock/MiniMax standardization + safety flags |
| `building_fhir` | `running` / `complete` | FHIR R4 Bundle construction |
| `validating` | `running` / `complete` | 5 safety checks |
| `complete` | `complete` | Full FHIR JSON + validation results |

### `GET /api/health`
Returns service status and env var presence check (no values exposed).

---

## The Pitch

> *"There are 1.3 billion people in emerging markets whose healthcare runs on paper. BioVault is the bridge between handwritten clinical records and modern EHR systems — catching fatal medication errors before they happen, at the speed of AI."*

**Built for:** Patients in hospitals that can't afford fully digital systems.  
**Built with:** MiniMax · AWS Bedrock · CopilotKit · Datadog · FHIR R4  
**Demo patient:** Real AML chemotherapy chart, Delta Hospital Ltd., Oncology Unit, Bangladesh.

---

*Built at a hackathon. Patient data in the demo is real but de-identified in all outputs.*
