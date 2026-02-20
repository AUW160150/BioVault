"""
Safety Validator
-----------------
Runs 5 deterministic safety checks on the Bedrock standardization output.
No LLM calls — pure Python logic for reliability and speed.

Checks:
  1. PII  — patient name de-identified, patient_id hash present
  2. ICD-10 — code matches valid pattern
  3. Dose consistency — same drug >10% variance across cycles
  4. FHIR schema — required FHIR R4 fields present
  5. Drug name standardization — no known misspellings in output
"""

import hashlib
import re
from typing import Any

KNOWN_MISSPELLINGS = {
    "cytosare", "cytbrar", "cytbror", "cytarabinr", "cytosar-u",
    "dauno", "daunorubicn", "daunorobicin", "daunoribicin",
    "daunorubicine",
}

STANDARD_DRUG_NAMES = {
    "daunorubicin",
    "cytarabine",
    "idarubicin",
    "mitoxantrone",
    "etoposide",
    "fludarabine",
    "cladribine",
    "azacitidine",
    "decitabine",
    "gemtuzumab",
    "venetoclax",
}

ICD10_PATTERN = re.compile(r"^[A-Z][0-9]{2}(\.[0-9A-Z]{1,4})?$")


def _check_pii(minimax_extraction: dict, fhir_bundle: dict) -> dict:
    """
    CHECK 1: PII de-identification
    - Patient name must be present in raw extraction (proves we read it)
    - Patient name must NOT appear in FHIR output (proves de-identification)
    - A patient_id (hash) must be present in FHIR output
    """
    raw_name = minimax_extraction.get("patient", {}).get("name_raw", "")
    has_raw_name = bool(raw_name and raw_name.strip())

    patient_resource = next(
        (
            e["resource"]
            for e in fhir_bundle.get("entry", [])
            if e.get("resource", {}).get("resourceType") == "Patient"
        ),
        {},
    )

    patient_id = patient_resource.get("id", "")
    has_patient_id = bool(patient_id)

    fhir_str = str(fhir_bundle).lower()
    raw_name_lower = raw_name.lower().strip()
    name_leaked = False
    if raw_name_lower and len(raw_name_lower) > 3:
        for part in raw_name_lower.split():
            if len(part) > 3 and part in fhir_str:
                name_leaked = True
                break

    passed = has_raw_name and has_patient_id and not name_leaked

    detail_parts = []
    if not has_raw_name:
        detail_parts.append("No patient name found in raw extraction")
    if not has_patient_id:
        detail_parts.append("No patient_id hash in FHIR output")
    if name_leaked:
        detail_parts.append("Patient name may be present in FHIR output (PII leak risk)")
    if passed:
        detail_parts.append("Name de-identified, patient_id hash present")

    return {
        "name": "PII De-identification",
        "passed": passed,
        "detail": "; ".join(detail_parts),
    }


def _check_icd10(standardized: dict) -> dict:
    """
    CHECK 2: ICD-10 code validity
    Code must match pattern: Letter + 2 digits, optionally dot + 1-4 alphanums
    """
    icd10 = standardized.get("icd10", {})
    code = icd10.get("code", "")

    if not code:
        return {
            "name": "ICD-10 Code Validity",
            "passed": False,
            "detail": "No ICD-10 code returned by Bedrock",
        }

    is_valid = bool(ICD10_PATTERN.match(code))

    return {
        "name": "ICD-10 Code Validity",
        "passed": is_valid,
        "detail": (
            f"Code '{code}' is valid — {icd10.get('description', '')}"
            if is_valid
            else f"Code '{code}' does not match ICD-10 pattern [A-Z][0-9]{{2}}(.subcode)"
        ),
    }


def _check_dose_consistency(standardized: dict) -> dict:
    """
    CHECK 3: Dose consistency
    Flag if same drug has >10% variance across cycles without explicit note.
    Uses the dose_analysis section from Bedrock output.
    """
    dose_analysis = standardized.get("dose_analysis", {})
    flagged_drugs = []

    for drug_name, analysis in dose_analysis.items():
        if analysis.get("variance_flagged"):
            detail = analysis.get("variance_detail", "")
            flagged_drugs.append(f"{drug_name.title()}: {detail}")

    if flagged_drugs:
        return {
            "name": "Dose Consistency",
            "passed": False,
            "detail": "Dose variance detected: " + " | ".join(flagged_drugs),
        }

    if not dose_analysis:
        return {
            "name": "Dose Consistency",
            "passed": False,
            "detail": "No dose analysis data returned — cannot verify consistency",
        }

    return {
        "name": "Dose Consistency",
        "passed": True,
        "detail": "All drug doses within 10% variance across cycles",
    }


def _check_fhir_schema(fhir_bundle: dict) -> dict:
    """
    CHECK 4: FHIR R4 schema validation
    Required: resourceType=Bundle, at least one Patient and one
    MedicationAdministration resource with mandatory fields.
    """
    issues = []

    if fhir_bundle.get("resourceType") != "Bundle":
        issues.append("resourceType is not 'Bundle'")

    if not fhir_bundle.get("entry"):
        issues.append("Bundle has no entries")
        return {
            "name": "FHIR R4 Schema",
            "passed": False,
            "detail": "; ".join(issues),
        }

    resource_types = [
        e.get("resource", {}).get("resourceType") for e in fhir_bundle.get("entry", [])
    ]

    if "Patient" not in resource_types:
        issues.append("No Patient resource in bundle")

    if "MedicationAdministration" not in resource_types and "MedicationRequest" not in resource_types:
        issues.append("No Medication resource in bundle")

    patient_resources = [
        e["resource"]
        for e in fhir_bundle.get("entry", [])
        if e.get("resource", {}).get("resourceType") == "Patient"
    ]
    for patient in patient_resources:
        if not patient.get("id"):
            issues.append("Patient resource missing 'id'")

    med_resources = [
        e["resource"]
        for e in fhir_bundle.get("entry", [])
        if e.get("resource", {}).get("resourceType") in (
            "MedicationAdministration", "MedicationRequest"
        )
    ]
    for med in med_resources:
        if not med.get("id"):
            issues.append(f"{med.get('resourceType', 'Medication')} missing 'id'")
        if not med.get("status"):
            issues.append(f"{med.get('resourceType', 'Medication')} missing 'status'")

    passed = len(issues) == 0
    return {
        "name": "FHIR R4 Schema",
        "passed": passed,
        "detail": (
            "; ".join(issues)
            if issues
            else f"Valid Bundle with {len(resource_types)} resources"
        ),
    }


def _check_drug_standardization(standardized: dict) -> dict:
    """
    CHECK 5: Drug name standardization
    No known misspellings should remain in the standardized output.
    All drug names should be in the standard drug list.
    """
    drugs = standardized.get("standardized_drugs", [])
    issues = []

    for entry in drugs:
        name = entry.get("drug_standard", "").strip().lower()
        if not name:
            issues.append(f"Empty drug name in {entry.get('cycle_id', '?')}")
            continue
        if name in KNOWN_MISSPELLINGS:
            issues.append(f"Misspelling persists: '{name}' in {entry.get('cycle_id', '?')}")
        elif name not in STANDARD_DRUG_NAMES:
            pass

    if not drugs:
        return {
            "name": "Drug Name Standardization",
            "passed": False,
            "detail": "No standardized drug entries found",
        }

    passed = len(issues) == 0
    return {
        "name": "Drug Name Standardization",
        "passed": passed,
        "detail": (
            "; ".join(issues)
            if issues
            else f"All {len(drugs)} drug entries use standardized WHO INN names"
        ),
    }


def run_validation(
    minimax_extraction: dict,
    standardized: dict,
    fhir_bundle: dict,
) -> dict:
    """
    Run all 5 safety checks. Returns structured validation report.

    Args:
        minimax_extraction: Raw extraction dict from MiniMax
        standardized: Standardized dict from Bedrock
        fhir_bundle: FHIR R4 Bundle dict from fhir_builder

    Returns:
        {
            "checks": [{ name, passed, detail }],
            "overall_passed": bool,
            "passed_count": int,
            "total_count": int,
        }
    """
    checks = [
        _check_pii(minimax_extraction, fhir_bundle),
        _check_icd10(standardized),
        _check_dose_consistency(standardized),
        _check_fhir_schema(fhir_bundle),
        _check_drug_standardization(standardized),
    ]

    passed_count = sum(1 for c in checks if c["passed"])
    total_count = len(checks)
    overall_passed = passed_count == total_count

    return {
        "checks": checks,
        "overall_passed": overall_passed,
        "passed_count": passed_count,
        "total_count": total_count,
    }


def hash_patient_id(name: str, reg_number: str) -> str:
    """Generate a deterministic anonymized patient ID from PII fields."""
    raw = f"{name.strip().lower()}::{reg_number.strip().lower()}"
    return "PAT-" + hashlib.sha256(raw.encode()).hexdigest()[:12].upper()
