"""Generate sample_data/demo_patient.json: a FICTIONAL ED patient as a FHIR R4 Bundle.

The case is built to exercise all three reviewers:
  labs        - hyperkalemia, AKI vs prior baseline, supratherapeutic INR, mild troponin rise
  imaging     - CXR with effusion, plus an old CT with an incidental adrenal nodule needing follow-up
  medications - warfarin + TMP-SMX, ACE inhibitor + spironolactone with high K, metformin with AKI,
                NSAID with warfarin and AKI, penicillin allergy

Run:  python scripts/make_demo_data.py
"""
import base64
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

NOW = datetime(2026, 12, 11, 14, 30, tzinfo=timezone.utc)
PID = "demo-0001"
entries = []


def add(resource):
    entries.append({"fullUrl": f"urn:uuid:{resource['resourceType']}-{resource['id']}", "resource": resource})


def ts(days_ago=0, hours_ago=0):
    return (NOW - timedelta(days=days_ago, hours=hours_ago)).isoformat()


def concept(text, system=None, code=None):
    c = {"text": text}
    if code:
        c["coding"] = [{"system": system, "code": code, "display": text}]
    return c


add({
    "resourceType": "Patient", "id": PID,
    "name": [{"text": "Testpatient, Demo (FICTIONAL)", "family": "Testpatient", "given": ["Demo"]}],
    "gender": "male", "birthDate": str(date(1959, 3, 14)),
})

LOINC = "http://loinc.org"
LAB_CAT = [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category",
                        "code": "laboratory", "display": "Laboratory"}], "text": "Laboratory"}]
INTERP = "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation"

labs = [
    # id, name, loinc, value, unit, low, high, interp, days_ago, hours_ago
    ("k-now", "Potassium", "2823-3", 6.1, "mmol/L", 3.5, 5.1, "H", 0, 1),
    ("k-3mo", "Potassium", "2823-3", 4.6, "mmol/L", 3.5, 5.1, "N", 92, 0),
    ("na-now", "Sodium", "2951-2", 133, "mmol/L", 136, 145, "L", 0, 1),
    ("cr-now", "Creatinine", "2160-0", 2.4, "mg/dL", 0.7, 1.3, "H", 0, 1),
    ("cr-3mo", "Creatinine", "2160-0", 1.4, "mg/dL", 0.7, 1.3, "H", 92, 0),
    ("bun-now", "BUN", "3094-0", 48, "mg/dL", 7, 20, "H", 0, 1),
    ("glu-now", "Glucose", "2345-7", 212, "mg/dL", 70, 99, "H", 0, 1),
    ("hgb-now", "Hemoglobin", "718-7", 10.2, "g/dL", 13.5, 17.5, "L", 0, 1),
    ("hgb-3mo", "Hemoglobin", "718-7", 12.9, "g/dL", 13.5, 17.5, "L", 92, 0),
    ("wbc-now", "WBC", "6690-2", 11.8, "10*3/uL", 4.5, 11.0, "H", 0, 1),
    ("plt-now", "Platelets", "777-3", 188, "10*3/uL", 150, 400, "N", 0, 1),
    ("inr-now", "INR", "6301-6", 4.9, "", 0.9, 1.1, "HH", 0, 1),
    ("inr-1mo", "INR", "6301-6", 2.6, "", 0.9, 1.1, "H", 30, 0),
    ("trop-now", "Troponin T, high sensitivity", "67151-1", 31, "ng/L", 0, 22, "H", 0, 1),
    ("lact-now", "Lactate", "2524-7", 1.4, "mmol/L", 0.5, 2.0, "N", 0, 1),
]
for lid, name, code, val, unit, low, high, interp, d, h in labs:
    obs = {
        "resourceType": "Observation", "id": lid, "status": "final", "category": LAB_CAT,
        "code": concept(name, LOINC, code), "subject": {"reference": f"Patient/{PID}"},
        "effectiveDateTime": ts(d, h),
        "valueQuantity": {"value": val, "unit": unit},
        "referenceRange": [{"low": {"value": low, "unit": unit}, "high": {"value": high, "unit": unit}}],
    }
    if interp:
        obs["interpretation"] = [{"coding": [{"system": INTERP, "code": interp}]}]
    add(obs)

RAD_CAT = [{"coding": [{"system": LOINC, "code": "LP29684-5", "display": "Radiology"}], "text": "Radiology"}]


def report(rid, name, days_ago, conclusion, body):
    add({
        "resourceType": "DiagnosticReport", "id": rid, "status": "final", "category": RAD_CAT,
        "code": {"text": name}, "subject": {"reference": f"Patient/{PID}"},
        "effectiveDateTime": ts(days_ago), "conclusion": conclusion,
        "presentedForm": [{"contentType": "text/plain",
                           "data": base64.b64encode(body.encode()).decode()}],
    })


report("cxr-now", "XR Chest 2 Views", 0,
       "Mild cardiomegaly. Small right pleural effusion.",
       "EXAM: XR chest PA and lateral.\nINDICATION: Weakness, shortness of breath.\n"
       "FINDINGS: Mild cardiomegaly. Small right pleural effusion with adjacent atelectasis. "
       "No focal consolidation. No pneumothorax.\nIMPRESSION: Mild cardiomegaly. Small right pleural effusion.")
report("ct-abd-6mo", "CT Abdomen Pelvis with contrast", 185,
       "No acute abdominal process. Incidental 2.1 cm left adrenal nodule.",
       "EXAM: CT abdomen/pelvis with IV contrast.\nINDICATION: Left lower quadrant pain.\n"
       "FINDINGS: Mild sigmoid diverticulosis without diverticulitis. Incidental 2.1 cm left adrenal "
       "nodule, indeterminate on this exam.\nIMPRESSION: 1. No acute abdominal process. "
       "2. Indeterminate 2.1 cm left adrenal nodule. Recommend dedicated adrenal protocol CT or MRI "
       "for further characterization.")

RXNORM = "http://www.nlm.nih.gov/research/umls/rxnorm"
COMMUNITY = [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/medicationrequest-category",
                          "code": "community", "display": "Community"}], "text": "Community"}]
meds = [
    # id, name, sig, days_ago, reported_by_patient
    ("warfarin", "warfarin 5 mg tablet", "5 mg by mouth daily", 400, False),
    ("tmpsmx", "sulfamethoxazole-trimethoprim 800-160 mg tablet", "1 tablet by mouth twice daily x 7 days (UTI)", 5, False),
    ("lisinopril", "lisinopril 40 mg tablet", "40 mg by mouth daily", 700, False),
    ("spironolactone", "spironolactone 25 mg tablet", "25 mg by mouth daily", 120, False),
    ("metformin", "metformin 1000 mg tablet", "1000 mg by mouth twice daily", 900, False),
    ("ibuprofen", "ibuprofen 200 mg tablet (OTC)", "600 mg by mouth three times daily as needed for knee pain", 14, True),
    ("atorvastatin", "atorvastatin 40 mg tablet", "40 mg by mouth nightly", 900, False),
    ("metoprolol", "metoprolol succinate 50 mg ER tablet", "50 mg by mouth daily", 400, False),
]
for mid, name, sig, d, reported in meds:
    add({
        "resourceType": "MedicationRequest", "id": mid, "status": "active", "intent": "order",
        "category": COMMUNITY, "medicationCodeableConcept": {"text": name},
        "subject": {"reference": f"Patient/{PID}"}, "authoredOn": ts(d),
        "reportedBoolean": reported, "dosageInstruction": [{"text": sig}],
    })

add({
    "resourceType": "AllergyIntolerance", "id": "pcn", "patient": {"reference": f"Patient/{PID}"},
    "clinicalStatus": {"text": "Active"}, "criticality": "high",
    "code": {"text": "Penicillin"}, "reaction": [{"manifestation": [{"text": "Hives, throat swelling"}]}],
})

for cid, name in [("afib", "Atrial fibrillation"), ("htn", "Essential hypertension"),
                  ("t2dm", "Type 2 diabetes mellitus"), ("ckd", "Chronic kidney disease stage 3a"),
                  ("hf", "Heart failure with reduced ejection fraction")]:
    add({"resourceType": "Condition", "id": cid, "subject": {"reference": f"Patient/{PID}"},
         "clinicalStatus": {"text": "Active"}, "code": {"text": name}})

bundle = {"resourceType": "Bundle", "type": "collection",
          "meta": {"tag": [{"code": "SYNTHETIC", "display": "Fictional patient for testing. Not real PHI."}]},
          "entry": entries}
out = Path(__file__).resolve().parent.parent / "sample_data" / "demo_patient.json"
out.write_text(json.dumps(bundle, indent=1))
print(f"Wrote {len(entries)} resources to {out}")
