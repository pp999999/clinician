"""Read-only FHIR R4 access.

Two data sources share one interface (`fetch_patient_data`):
  * FhirClient  - talks to a live FHIR server (default: Oracle Health's open sandbox)
  * DemoSource  - reads a bundled synthetic patient from sample_data/, works offline

Only HTTP GET is ever used. Nothing here can write to an EHR.
"""
from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path

import requests

from . import config

FHIR_JSON = "application/fhir+json"
DEMO_BUNDLE = Path(__file__).resolve().parent.parent / "sample_data" / "demo_patient.json"


@dataclass
class PatientData:
    """Raw FHIR resources for one patient, grouped by resource type."""

    patient: dict
    observations: list[dict] = field(default_factory=list)
    diagnostic_reports: list[dict] = field(default_factory=list)
    medication_requests: list[dict] = field(default_factory=list)
    allergies: list[dict] = field(default_factory=list)
    conditions: list[dict] = field(default_factory=list)
    # Text of attached reports (e.g. a radiology read), keyed by "DiagnosticReport/<id>"
    report_texts: dict[str, str] = field(default_factory=dict)
    # Problems pulling a resource type are recorded, not fatal, and shown to the user.
    errors: list[str] = field(default_factory=list)
    source_label: str = ""


class FhirClient:
    def __init__(self, base_url: str = config.FHIR_BASE_URL, timeout: int = 30):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers["Accept"] = FHIR_JSON

    def read(self, resource_type: str, resource_id: str) -> dict:
        resp = self.session.get(f"{self.base_url}/{resource_type}/{resource_id}", timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()

    def search(self, resource_type: str, params: dict, max_pages: int = config.MAX_PAGES_PER_QUERY) -> list[dict]:
        """Run a search and follow 'next' links, up to max_pages pages."""
        url = f"{self.base_url}/{resource_type}"
        resources: list[dict] = []
        for _ in range(max_pages):
            resp = self.session.get(url, params=params, timeout=self.timeout)
            resp.raise_for_status()
            bundle = resp.json()
            for entry in bundle.get("entry", []):
                res = entry.get("resource", {})
                if res.get("resourceType") == resource_type:  # skip OperationOutcome entries
                    resources.append(res)
            next_url = next((l["url"] for l in bundle.get("link", []) if l.get("relation") == "next"), None)
            if not next_url:
                break
            url, params = next_url, None  # the next link already carries the query
        return resources

    def fetch_attachment_text(self, url: str) -> str | None:
        """Download a report's attached text (often a Binary resource). Returns None on failure."""
        try:
            resp = self.session.get(url, headers={"Accept": "text/plain, text/html, application/fhir+json"},
                                    timeout=self.timeout)
            resp.raise_for_status()
        except requests.RequestException:
            return None
        ctype = resp.headers.get("Content-Type", "")
        if "json" in ctype:
            # A FHIR Binary resource: the text is base64 in .data
            data = resp.json().get("data")
            if not data:
                return None
            text = base64.b64decode(data).decode("utf-8", errors="replace")
        else:
            text = resp.text
        return html_to_text(text)

    def fetch_patient_data(self, patient_id: str) -> PatientData:
        patient = self.read("Patient", patient_id)  # a bad ID should fail loudly
        data = PatientData(patient=patient, source_label=f"Live FHIR server: {self.base_url}")

        queries = [
            ("observations", "Observation", {"patient": patient_id, "category": "laboratory", "_count": 100}),
            ("diagnostic_reports", "DiagnosticReport", {"patient": patient_id, "_count": 50}),
            ("medication_requests", "MedicationRequest", {"patient": patient_id, "_count": 100}),
            ("allergies", "AllergyIntolerance", {"patient": patient_id}),
            ("conditions", "Condition", {"patient": patient_id}),
        ]
        for attr, rtype, params in queries:
            try:
                setattr(data, attr, self.search(rtype, params))
            except requests.RequestException as exc:
                data.errors.append(f"Could not load {rtype}: {exc}")

        for report in data.diagnostic_reports:
            for form in report.get("presentedForm", []):
                ctype = form.get("contentType", "")
                if "text" not in ctype and "html" not in ctype:
                    continue  # skip PDFs/images for now
                text = None
                if form.get("data"):
                    text = html_to_text(base64.b64decode(form["data"]).decode("utf-8", errors="replace"))
                elif form.get("url"):
                    text = self.fetch_attachment_text(form["url"])
                if text:
                    data.report_texts[f"DiagnosticReport/{report.get('id')}"] = text[: config.MAX_REPORT_CHARS]
                    break
        return data


class DemoSource:
    """A fictional ED patient stored as a FHIR Bundle. No network needed."""

    def __init__(self, path: Path = DEMO_BUNDLE):
        self.path = path

    def fetch_patient_data(self, patient_id: str | None = None) -> PatientData:
        bundle = json.loads(self.path.read_text())
        _shift_dates_to_now(bundle)
        by_type: dict[str, list[dict]] = {}
        for entry in bundle.get("entry", []):
            res = entry["resource"]
            by_type.setdefault(res["resourceType"], []).append(res)
        data = PatientData(
            patient=by_type["Patient"][0],
            observations=by_type.get("Observation", []),
            diagnostic_reports=by_type.get("DiagnosticReport", []),
            medication_requests=by_type.get("MedicationRequest", []),
            allergies=by_type.get("AllergyIntolerance", []),
            conditions=by_type.get("Condition", []),
            source_label="Built-in demo patient (fictional, offline)",
        )
        for report in data.diagnostic_reports:
            for form in report.get("presentedForm", []):
                if form.get("data"):
                    text = base64.b64decode(form["data"]).decode("utf-8")
                    data.report_texts[f"DiagnosticReport/{report['id']}"] = html_to_text(text)
        return data


DATE_KEYS = ("effectiveDateTime", "authoredOn", "issued", "recordedDate", "onsetDateTime")


def _shift_dates_to_now(bundle: dict) -> None:
    """Move the demo patient's dates so the newest result is about an hour old, as in a live ED visit."""
    resources = [e["resource"] for e in bundle.get("entry", [])]
    stamps = [datetime.fromisoformat(r[k]) for r in resources for k in DATE_KEYS if r.get(k)]
    if not stamps:
        return
    delta = datetime.now(timezone.utc) - timedelta(hours=1) - max(stamps)
    for r in resources:
        for k in DATE_KEYS:
            if r.get(k):
                r[k] = (datetime.fromisoformat(r[k]) + delta).isoformat(timespec="minutes")


def html_to_text(text: str) -> str:
    """Crude HTML -> plain text, good enough for report bodies."""
    if "<" not in text:
        return text.strip()
    text = re.sub(r"(?is)<(script|style).*?</\1>", "", text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</h\d>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = unescape(text).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()
