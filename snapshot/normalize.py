"""Turn raw FHIR resources into small, flat records.

Every record keeps a `ref` such as "Observation/123". That ref is what Claude must cite
for each flag, and what the screen uses to show the clinician the exact source data.
"""
from __future__ import annotations

import re
from datetime import date

from . import config
from .fhir_client import PatientData

# FHIR interpretation codes (v3 ObservationInterpretation) that mean "not normal".
ABNORMAL_CODES = {"H", "L", "A", "HH", "LL", "AA", "HU", "LU", ">", "<", "POS", "DET", "R"}
CRITICAL_CODES = {"HH", "LL", "AA", "HU", "LU"}

RADIOLOGY_PATTERN = re.compile(
    r"\b(rad|radiology|imaging|lp29684-5|xr|x-ray|xray|ct|cta|mri|mra|ultrasound|us|nm|pet|mammogram|fluoro\w*)\b"
)


def _text(concept: dict | None) -> str:
    if not concept:
        return ""
    if concept.get("text"):
        return concept["text"]
    for coding in concept.get("coding", []):
        if coding.get("display"):
            return coding["display"]
        if coding.get("code"):
            return coding["code"]
    return ""


def _codes(concept: dict | None) -> list[str]:
    return [c.get("code", "") for c in (concept or {}).get("coding", []) if c.get("code")]


def _quantity(q: dict | None) -> str:
    if not q or q.get("value") is None:
        return ""
    comparator = q.get("comparator", "")
    unit = q.get("unit") or q.get("code") or ""
    return f"{comparator}{q['value']} {unit}".strip()


def _value(obj: dict) -> str:
    if "valueQuantity" in obj:
        return _quantity(obj["valueQuantity"])
    if "valueCodeableConcept" in obj:
        return _text(obj["valueCodeableConcept"])
    for key in ("valueString", "valueBoolean", "valueInteger", "valueDateTime"):
        if key in obj:
            return str(obj[key])
    return ""


def _range(obj: dict) -> str:
    ranges = obj.get("referenceRange") or []
    if not ranges:
        return ""
    r = ranges[0]
    if r.get("text"):
        return r["text"]
    low, high = _quantity(r.get("low")), _quantity(r.get("high"))
    if low and high:
        return f"{low} - {high}"
    return f">= {low}" if low else (f"<= {high}" if high else "")


def _interpretation(obj: dict) -> str:
    for interp in obj.get("interpretation") or []:
        codes = _codes(interp)
        if codes:
            return codes[0].upper()
    return ""


def _when(obj: dict) -> str:
    for key in ("effectiveDateTime", "issued", "authoredOn", "recordedDate", "onsetDateTime"):
        if obj.get(key):
            return obj[key]
    period = obj.get("effectivePeriod") or {}
    return period.get("start", "")


def normalize_patient(p: dict) -> dict:
    name = ""
    if p.get("name"):
        n = p["name"][0]
        name = n.get("text") or " ".join(n.get("given", []) + [n.get("family", "")]).strip()
    age = None
    if p.get("birthDate"):
        try:
            b = date.fromisoformat(p["birthDate"][:10])
            today = date.today()
            age = today.year - b.year - ((today.month, today.day) < (b.month, b.day))
        except ValueError:
            pass
    return {"ref": f"Patient/{p.get('id')}", "name": name, "age": age,
            "sex": p.get("gender", ""), "birth_date": p.get("birthDate", "")}


def normalize_lab(o: dict) -> list[dict]:
    """One record per result. Panels with components (e.g. blood pressure) are split up."""
    base = {
        "ref": f"Observation/{o.get('id')}",
        "status": o.get("status", ""),
        "date": _when(o),
    }
    if o.get("component") and not any(k.startswith("value") for k in o):
        return [{**base, "test": f"{_text(o.get('code'))}: {_text(c.get('code'))}", "value": _value(c),
                 "reference_range": _range(c), "ehr_flag": _interpretation(c)} for c in o["component"]]
    rec = {**base, "test": _text(o.get("code")), "value": _value(o),
           "reference_range": _range(o), "ehr_flag": _interpretation(o)}
    if o.get("note"):
        rec["note"] = " ".join(n.get("text", "") for n in o["note"])
    return [rec]


def is_radiology(report: dict) -> bool:
    words = " ".join(_text(c).lower() + " " + " ".join(_codes(c)).lower() for c in report.get("category", []))
    words += " " + _text(report.get("code")).lower() + " "
    return bool(RADIOLOGY_PATTERN.search(words))


def normalize_report(r: dict, report_texts: dict[str, str]) -> dict:
    ref = f"DiagnosticReport/{r.get('id')}"
    return {
        "ref": ref,
        "report": _text(r.get("code")),
        "category": ", ".join(_text(c) for c in r.get("category", [])),
        "status": r.get("status", ""),
        "date": _when(r),
        "conclusion": r.get("conclusion", ""),
        "text": report_texts.get(ref, ""),
    }


def normalize_med(m: dict) -> dict:
    med = _text(m.get("medicationCodeableConcept")) or (m.get("medicationReference") or {}).get("display", "")
    dosage = "; ".join(d.get("text", "") for d in m.get("dosageInstruction", []) if d.get("text"))
    categories = ", ".join(_text(c) for c in m.get("category", []))
    return {
        "ref": f"MedicationRequest/{m.get('id')}",
        "medication": med,
        "dosage": dosage,
        "status": m.get("status", ""),
        "intent": m.get("intent", ""),
        "category": categories,  # e.g. "Community" / "Patient Specified" usually means home med
        "reported_by_patient": bool(m.get("reportedBoolean")),
        "authored": m.get("authoredOn", ""),
    }


def normalize_allergy(a: dict) -> dict:
    reactions = "; ".join(_text(m) for r in a.get("reaction", []) for m in r.get("manifestation", []))
    return {"ref": f"AllergyIntolerance/{a.get('id')}", "substance": _text(a.get("code")),
            "reaction": reactions, "criticality": a.get("criticality", ""),
            "status": _text(a.get("clinicalStatus"))}


def normalize_condition(c: dict) -> dict:
    return {"ref": f"Condition/{c.get('id')}", "condition": _text(c.get("code")),
            "status": _text(c.get("clinicalStatus")), "onset": _when(c)}


def _newest_first(records: list[dict]) -> list[dict]:
    return sorted(records, key=lambda r: r.get("date") or r.get("authored") or "", reverse=True)


def normalize_all(data: PatientData) -> dict:
    """Return {'patient', 'labs', 'imaging', 'other_reports', 'medications', 'allergies', 'conditions'}."""
    labs = [rec for o in data.observations for rec in normalize_lab(o)
            if o.get("status") not in ("entered-in-error", "cancelled")]
    reports = [r for r in data.diagnostic_reports if r.get("status") not in ("entered-in-error", "cancelled")]
    imaging = [normalize_report(r, data.report_texts) for r in reports if is_radiology(r)]
    other = [normalize_report(r, data.report_texts) for r in reports if not is_radiology(r)]
    meds = [normalize_med(m) for m in data.medication_requests if m.get("status") != "entered-in-error"]
    return {
        "patient": normalize_patient(data.patient),
        "labs": _newest_first(labs)[: config.MAX_LABS],
        "imaging": _newest_first(imaging)[: config.MAX_REPORTS],
        "other_reports": _newest_first(other)[: config.MAX_REPORTS],
        "medications": _newest_first(meds),
        "allergies": [normalize_allergy(a) for a in data.allergies],
        "conditions": [normalize_condition(c) for c in data.conditions],
    }


def ehr_flagged_labs(labs: list[dict]) -> list[dict]:
    """Labs the EHR itself marked abnormal. Used as a safety net against the AI missing something."""
    return [l for l in labs if l.get("ehr_flag") in ABNORMAL_CODES]
