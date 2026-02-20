"""
BioVault FastAPI Backend
-------------------------
Endpoints:
  POST /api/process  — multipart image upload → SSE streaming pipeline
  GET  /api/health   — service status + env check

Pipeline (streaming via SSE):
  1. MiniMax Vision    → extract structured data from image
  2. AWS Bedrock       → standardize + ICD-10 + safety flags
  3. FHIR Builder      → build FHIR R4 Bundle
  4. Validator         → run 5 safety checks
  5. Complete          → emit final JSON payload
"""

import json
import logging
import os
import tempfile
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("biovault.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    from backend.utils.datadog_tracer import init_tracer
    init_tracer()
    logger.info("BioVault backend started")
    yield
    logger.info("BioVault backend shutting down")


app = FastAPI(
    title="BioVault Clinical Document Intelligence API",
    description="Extracts, standardizes, and safety-validates handwritten chemotherapy charts",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://localhost:3001",
        "http://localhost:3002",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:3001",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _sse_event(step: str, status: str, message: str, data: dict = None) -> str:
    """Format a Server-Sent Event string."""
    payload = {
        "step": step,
        "status": status,
        "message": message,
        "data": data or {},
    }
    return f"data: {json.dumps(payload)}\n\n"


async def _run_pipeline(image_path: str) -> AsyncGenerator[str, None]:
    """
    Core processing pipeline — yields SSE events at each step.
    """
    from backend.agents import minimax_agent, bedrock_agent
    from backend.agents.validator import run_validation
    from backend.utils.datadog_tracer import record_llm_call
    from backend.utils.fhir_builder import build_fhir_bundle

    # ── Step 1: MiniMax Vision Extraction ─────────────────────────────────────
    yield _sse_event(
        step="extracting",
        status="running",
        message="Sending chart to MiniMax Vision (MiniMax-Text-01)...",
    )

    try:
        minimax_result = minimax_agent.extract_from_image(
            image_path=image_path,
            tracer=record_llm_call,
        )
    except Exception as e:
        yield _sse_event(
            step="extracting",
            status="error",
            message=f"MiniMax extraction failed: {e}",
        )
        return

    extraction = minimax_result["extraction"]
    yield _sse_event(
        step="extracting",
        status="complete",
        message=(
            f"Extraction complete ({minimax_result['latency_ms']}ms) — "
            f"{len(extraction.get('cycles', []))} cycles found, "
            f"confidence={extraction.get('overall_confidence', 0):.2f}"
        ),
        data={
            "latency_ms": minimax_result["latency_ms"],
            "tokens_used": minimax_result["tokens_used"],
            "cycles_found": len(extraction.get("cycles", [])),
            "flags": extraction.get("flags", []),
        },
    )

    # ── Step 2: AWS Bedrock Standardization ───────────────────────────────────
    yield _sse_event(
        step="standardizing",
        status="running",
        message="Standardizing with AWS Bedrock (Claude-3-Haiku) — MiniMax fallback if access denied...",
    )

    try:
        bedrock_result = bedrock_agent.standardize_extraction(
            raw_extraction=extraction,
            tracer=record_llm_call,
        )
    except Exception as e:
        yield _sse_event(
            step="standardizing",
            status="error",
            message=f"Bedrock standardization failed: {e}",
        )
        return

    standardized = bedrock_result["standardized"]
    icd10 = standardized.get("icd10", {})
    safety_flags = standardized.get("safety_flags", [])
    high_flags = [f for f in safety_flags if f.get("severity") == "HIGH"]

    yield _sse_event(
        step="standardizing",
        status="complete",
        message=(
            f"Standardized via {bedrock_result['model']} ({bedrock_result['latency_ms']}ms) — "
            f"ICD-10: {icd10.get('code', '?')} — "
            f"{len(safety_flags)} safety flags ({len(high_flags)} HIGH)"
        ),
        data={
            "latency_ms": bedrock_result["latency_ms"],
            "icd10_code": icd10.get("code"),
            "icd10_description": icd10.get("description"),
            "safety_flags": safety_flags,
            "standardized_drugs": standardized.get("standardized_drugs", []),
        },
    )

    if high_flags:
        for flag in high_flags:
            yield _sse_event(
                step="standardizing",
                status="flag",
                message=f"⚠ HIGH: {flag.get('description', '')}",
                data=flag,
            )

    # ── Step 3: Build FHIR R4 Bundle ──────────────────────────────────────────
    yield _sse_event(
        step="building_fhir",
        status="running",
        message="Building FHIR R4 Bundle...",
    )

    try:
        fhir_bundle = build_fhir_bundle(
            minimax_extraction=extraction,
            standardized=standardized,
        )
    except Exception as e:
        yield _sse_event(
            step="building_fhir",
            status="error",
            message=f"FHIR build failed: {e}",
        )
        return

    resource_count = len(fhir_bundle.get("entry", []))
    yield _sse_event(
        step="building_fhir",
        status="complete",
        message=f"FHIR Bundle built — {resource_count} resources",
        data={"resource_count": resource_count},
    )

    # ── Step 4: Safety Validation ──────────────────────────────────────────────
    yield _sse_event(
        step="validating",
        status="running",
        message="Running 5 safety checks...",
    )

    try:
        validation = run_validation(
            minimax_extraction=extraction,
            standardized=standardized,
            fhir_bundle=fhir_bundle,
        )
    except Exception as e:
        yield _sse_event(
            step="validating",
            status="error",
            message=f"Validation failed: {e}",
        )
        return

    passed = validation["passed_count"]
    total = validation["total_count"]
    yield _sse_event(
        step="validating",
        status="complete",
        message=f"Validation: {passed}/{total} checks passed",
        data=validation,
    )

    # ── Step 5: Done ──────────────────────────────────────────────────────────
    yield _sse_event(
        step="complete",
        status="complete",
        message="Pipeline complete — document processed successfully",
        data={
            "fhir_bundle": fhir_bundle,
            "validation": validation,
            "extraction_summary": {
                "patient_id": fhir_bundle["entry"][0]["resource"]["id"]
                if fhir_bundle.get("entry")
                else None,
                "hospital": extraction.get("hospital", {}),
                "diagnosis": extraction.get("diagnosis", {}).get("text_raw"),
                "regimen": extraction.get("regimen", {}).get("name"),
                "cycles_count": len(extraction.get("cycles", [])),
                "flags": extraction.get("flags", []),
                "overall_confidence": extraction.get("overall_confidence"),
            },
            "performance": {
                "minimax_ms": minimax_result["latency_ms"],
                "bedrock_ms": bedrock_result["latency_ms"],
                "total_tokens": minimax_result["tokens_used"]
                + bedrock_result["input_tokens"]
                + bedrock_result["output_tokens"],
            },
        },
    )


@app.post("/api/process")
async def process_document(file: UploadFile = File(...)):
    """
    Accept a clinical document image and run the full AI pipeline.
    Returns a Server-Sent Event stream of progress + final results.
    """
    allowed_types = {"image/jpeg", "image/png", "image/gif", "image/webp"}
    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid file type '{file.content_type}'. Accepted: JPEG, PNG, GIF, WebP",
        )

    contents = await file.read()
    if len(contents) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 20MB)")

    suffix = "." + (file.filename or "image.jpg").rsplit(".", 1)[-1]
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(contents)
        tmp_path = tmp.name

    async def event_stream():
        try:
            async for event in _run_pipeline(tmp_path):
                yield event
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.get("/api/health")
async def health_check():
    """
    Service health check.
    Verifies env vars are configured without exposing values.
    """
    def is_set(key: str) -> bool:
        val = os.getenv(key, "")
        return bool(val) and not val.startswith("your_")

    return {
        "status": "healthy",
        "service": "biovault",
        "version": "1.0.0",
        "env_configured": {
            "minimax_api_key": is_set("MINIMAX_API_KEY"),
            "aws_access_key": is_set("AWS_ACCESS_KEY_ID"),
            "aws_secret_key": is_set("AWS_SECRET_ACCESS_KEY"),
            "aws_session_token": is_set("AWS_SESSION_TOKEN"),
            "datadog_api_key": is_set("DD_API_KEY"),
        },
        "aws_region": os.getenv("AWS_DEFAULT_REGION", "us-west-2"),
        "bedrock_model": "anthropic.claude-3-haiku-20240307-v1:0",
        "minimax_model": "MiniMax-Text-01",
    }
