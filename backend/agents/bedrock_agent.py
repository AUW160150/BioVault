"""
AWS Bedrock Standardization Agent
----------------------------------
Takes raw MiniMax extraction output and:
  1. Maps diagnosis → ICD-10 code
  2. Normalizes drug name variants
  3. Flags safety concerns (dose variance, date anomalies)
  4. Returns FHIR R4-structured output

Primary:  AWS Bedrock — anthropic.claude-3-haiku-20240307-v1:0  (us-west-2)
Fallback: MiniMax-M2.5 via OpenAI-compatible API (when Bedrock is unavailable)
"""

import json
import os
import time

import boto3
import httpx
from botocore.exceptions import ClientError
from dotenv import load_dotenv

load_dotenv()

AWS_REGION = os.getenv("AWS_DEFAULT_REGION", "us-west-2")
BEDROCK_MODEL_ID = "anthropic.claude-3-haiku-20240307-v1:0"

DRUG_ALIASES = {
    "daunorubicin": [
        "dauno", "daunorubicin", "daunorubicine", "daunomycin",
        "daunorubicn", "daunorobicin", "daunoribicin",
    ],
    "cytarabine": [
        "cytarabine", "cytarabinr", "cytarabine", "cytosare", "cytbrar",
        "cytosar", "cytosare", "ara-c", "arac", "cytosine arabinoside",
        "cytbrar", "cytbror", "cytbror", "cytbrar", "cytosar-u",
        "cytbrar", "cybrar", "cybrar",
    ],
}


def _get_bedrock_client():
    session = boto3.Session(
        aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY"),
        aws_session_token=os.getenv("AWS_SESSION_TOKEN"),
        region_name=AWS_REGION,
    )
    return session.client("bedrock-runtime")


STANDARDIZATION_PROMPT = """You are a clinical pharmacist and medical coder specializing in
oncology. You receive raw extracted data from a handwritten chemotherapy chart and must
standardize it for electronic health records.

Return ONLY valid JSON — no markdown, no explanation.

INPUT DATA:
{extraction_json}

Perform these tasks:

1. ICD-10 CODING: Map the diagnosis to the correct ICD-10-CM code.
   - Acute Myeloid Leukemia (AML) → C91.0 is WRONG. AML is C92.0x (Acute myeloblastic leukemia).
   - Verify: Acute myeloid leukemia without maturation → C92.00
   - Include full description.

2. DRUG STANDARDIZATION: Normalize all drug name variants to standard WHO INN names.
   Known variants in this chart:
   - "Dauno", "DAUNORUBICIN", "Daunorubicn" → "Daunorubicin"
   - "Cytosare", "Cytbrar", "cytbror", "Cytarabinr" → "Cytarabine"

3. DOSE ANALYSIS: For each drug across all cycles:
   - Calculate mean dose
   - Flag if any single dose deviates >10% from the mean
   - Note dose corrections or crossed-out values

4. SAFETY FLAGS: Identify any of the following:
   - Dose inconsistencies across cycles for the same drug
   - Date anomalies (e.g., remark dates that conflict with chart dates)
   - Illegible or ambiguous critical values
   - Missing required fields (dose, drug name, date)

Return this exact JSON structure:
{
  "icd10": {
    "code": "<e.g. C92.00>",
    "description": "<full ICD-10 description>",
    "confidence": <0.0-1.0>
  },
  "standardized_drugs": [
    {
      "cycle_id": "<e.g. C1D1>",
      "date": "<standardized date YYYY-MM-DD if inferable, else raw>",
      "drug_standard": "<WHO INN name>",
      "drug_raw": "<as written in chart>",
      "dose_mg": <numeric value or null>,
      "route": "<IV/IM/PO>",
      "diluent": "<e.g. Normal Saline 200mL>",
      "infusion_duration": "<e.g. 1 hour>",
      "name_was_corrected": <true/false>
    }
  ],
  "dose_analysis": {
    "daunorubicin": {
      "doses_mg": [<list of all numeric doses>],
      "mean_mg": <float>,
      "variance_flagged": <true/false>,
      "variance_detail": "<explanation or null>"
    },
    "cytarabine": {
      "doses_mg": [<list of all numeric doses>],
      "mean_mg": <float>,
      "variance_flagged": <true/false>,
      "variance_detail": "<explanation or null>"
    }
  },
  "safety_flags": [
    {
      "severity": "<HIGH/MEDIUM/LOW>",
      "category": "<DOSE_VARIANCE/DATE_ANOMALY/AMBIGUOUS_NAME/MISSING_DATA/OTHER>",
      "description": "<clear clinical description of the issue>",
      "cycles_affected": ["<e.g. C1D1>"]
    }
  ],
  "bedrock_notes": "<any additional clinical observations>"
}"""


def _standardize_with_minimax(raw_extraction: dict, tracer=None) -> dict:
    """
    MiniMax fallback for standardization when Bedrock is unavailable.
    Uses MiniMax-M2.5 via OpenAI-compatible endpoint (text only — no image).
    """
    start_time = time.time()
    api_key = os.getenv("MINIMAX_API_KEY", "")
    base_url = os.getenv("MINIMAX_BASE_URL", "https://api.minimax.io/v1")

    extraction_json = json.dumps(raw_extraction, indent=2)
    prompt = STANDARDIZATION_PROMPT.replace("{extraction_json}", extraction_json)

    payload = {
        "model": "MiniMax-M2.5",
        "messages": [
            {"role": "system", "name": "BioVault", "content": "You are a clinical pharmacist and medical coder. Return ONLY valid JSON."},
            {"role": "user", "name": "User", "content": prompt},
        ],
        "temperature": 0.1,
        "max_tokens": 4096,
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    with httpx.Client(timeout=90.0) as client:
        response = client.post(
            f"{base_url}/text/chatcompletion_v2",
            json=payload,
            headers=headers,
        )
        response.raise_for_status()

    elapsed_ms = int((time.time() - start_time) * 1000)
    resp_data = response.json()
    raw_content = resp_data["choices"][0]["message"]["content"]
    usage = resp_data.get("usage", {})

    # Strip <think>...</think> reasoning tags from MiniMax-M2.5 output
    import re
    raw_content = re.sub(r"<think>.*?</think>", "", raw_content, flags=re.DOTALL).strip()

    json_str = _extract_json_from_response(raw_content)
    try:
        standardized = json.loads(json_str)
    except json.JSONDecodeError as e:
        raise ValueError(f"MiniMax standardization returned invalid JSON: {e}\nRaw: {raw_content[:500]}")

    if tracer:
        tracer(
            agent_name="minimax_standardization_fallback",
            model="MiniMax-M2.5",
            input_tokens=usage.get("prompt_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
            latency_ms=elapsed_ms,
            success=True,
        )

    return {
        "standardized": standardized,
        "model": "MiniMax-M2.5 (Bedrock fallback)",
        "latency_ms": elapsed_ms,
        "input_tokens": usage.get("prompt_tokens", 0),
        "output_tokens": usage.get("completion_tokens", 0),
    }


def standardize_extraction(raw_extraction: dict, tracer=None) -> dict:
    """
    Pass MiniMax extraction through Bedrock Claude for clinical standardization.

    Args:
        raw_extraction: dict from minimax_agent.extract_from_image()["extraction"]
        tracer: Optional Datadog tracer callable

    Returns:
        dict with standardized clinical data and safety flags
    """
    start_time = time.time()

    if not os.getenv("AWS_ACCESS_KEY_ID") or os.getenv("AWS_ACCESS_KEY_ID") == "your_aws_access_key_id_here":
        raise ValueError("AWS credentials not set in .env")

    client = _get_bedrock_client()

    extraction_json = json.dumps(raw_extraction, indent=2)
    prompt = STANDARDIZATION_PROMPT.replace("{extraction_json}", extraction_json)

    request_body = {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": 4096,
        "temperature": 0.0,
        "messages": [
            {
                "role": "user",
                "content": prompt,
            }
        ],
    }

    try:
        response = client.invoke_model(
            modelId=BEDROCK_MODEL_ID,
            body=json.dumps(request_body),
            contentType="application/json",
            accept="application/json",
        )
    except ClientError as e:
        error_code = e.response["Error"]["Code"]
        if error_code in ("AccessDeniedException", "UnauthorizedException"):
            import logging
            logging.getLogger("biovault.bedrock").warning(
                "Bedrock access denied (%s) — falling back to MiniMax-M2.5", error_code
            )
            return _standardize_with_minimax(raw_extraction, tracer)
        raise RuntimeError(f"Bedrock API error [{error_code}]: {e}")

    elapsed_ms = int((time.time() - start_time) * 1000)

    response_body = json.loads(response["body"].read())
    raw_content = response_body["content"][0]["text"]

    input_tokens = response_body.get("usage", {}).get("input_tokens", 0)
    output_tokens = response_body.get("usage", {}).get("output_tokens", 0)

    json_str = _extract_json_from_response(raw_content)
    try:
        standardized = json.loads(json_str)
    except json.JSONDecodeError as e:
        raise ValueError(f"Bedrock returned invalid JSON: {e}\nRaw: {raw_content[:500]}")

    if tracer:
        tracer(
            agent_name="bedrock_standardization",
            model=BEDROCK_MODEL_ID,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=elapsed_ms,
            success=True,
        )

    return {
        "standardized": standardized,
        "model": BEDROCK_MODEL_ID,
        "latency_ms": elapsed_ms,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }


def _extract_json_from_response(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        start = 1 if lines[0].startswith("```") else 0
        end = len(lines)
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].strip() == "```":
                end = i
                break
        text = "\n".join(lines[start:end])
    return text.strip()
