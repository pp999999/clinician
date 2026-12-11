"""The Claude call: review the patient's data and return flags that cite their sources.

Safety design:
  * Claude must cite the exact record refs (e.g. "Observation/123") behind every flag.
  * We then CHECK those citations in code. A flag citing a record that doesn't exist is
    marked unverified, so the clinician can see it isn't backed by the chart.
  * Separately, labs the EHR itself marked abnormal are compared against Claude's flags,
    so anything critical that Claude did not mention is surfaced (see missed_critical_labs).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Literal

import anthropic
from pydantic import BaseModel, Field

from . import config
from .normalize import CRITICAL_CODES
from .reviewers import ALL_REVIEWERS, Reviewer

Severity = Literal["critical", "high", "moderate", "low"]
Domain = Literal["labs", "imaging", "medications"]
SEVERITY_ORDER = {"critical": 0, "high": 1, "moderate": 2, "low": 3}


class Flag(BaseModel):
    domain: Domain
    severity: Severity
    title: str = Field(description="Short headline, e.g. 'Potassium 6.1, rising'")
    detail: str = Field(description="Why this matters, in 1-3 sentences, with the actual values")
    consideration: str = Field(description="What the clinician may want to consider. Phrase as a consideration, not an order.")
    source_refs: list[str] = Field(description="Exact 'ref' values of every record this flag is based on")


class Snapshot(BaseModel):
    one_liner: str = Field(description="One or two sentence overview of the most important points")
    labs_summary: str
    imaging_summary: str
    medications_summary: str
    flags: list[Flag]
    data_gaps: list[str] = Field(description="Missing or unavailable data the clinician should know about")


SYSTEM_PROMPT = """\
You are a clinical decision-support assistant helping an emergency department physician
review a patient's chart quickly. You review data only; you do not diagnose or give orders.
The physician makes every decision.

Rules:
- Use only the data provided. Never invent values, dates, or findings.
- Every flag must list, in source_refs, the exact `ref` of each record it relies on.
- Be concise and specific: give the actual numbers, units and dates.
- Prefer a short list of flags that matter over an exhaustive list. Skip trivial abnormalities.
- severity: critical = needs attention now; high = important for this visit; moderate = should
  be addressed or followed up; low = worth knowing.
- If data is missing (e.g. no recent labs, report text unavailable), say so in data_gaps.
- If a section has nothing notable, say so plainly in its summary."""


def build_prompt(record: dict, reviewers: list[Reviewer] = ALL_REVIEWERS) -> str:
    """One prompt containing every reviewer's instructions and all of the patient's data."""
    sections = {k: record[k] for k in ("labs", "imaging", "other_reports", "medications", "allergies", "conditions")}
    parts = [
        f"Current date/time: {datetime.now(timezone.utc).isoformat(timespec='minutes')}",
        "## Patient",
        json.dumps(record["patient"]),
        "## Chart data (each record has a `ref` you must cite)",
    ]
    for name, rows in sections.items():
        parts.append(f"### {name} ({len(rows)} records)")
        parts.append(json.dumps(rows, separators=(",", ":")) if rows else "none")
    parts.append("## Your review tasks")
    for r in reviewers:
        parts.append(f"### {r.title} (flags with domain = \"{r.domain}\")\n{r.instructions}")
    return "\n\n".join(parts)


class ReviewError(RuntimeError):
    pass


def run_review(record: dict, client: anthropic.Anthropic | None = None) -> Snapshot:
    client = client or anthropic.Anthropic()
    response = client.beta.messages.parse(
        model=config.CLAUDE_MODEL,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": build_prompt(record)}],
        output_format=Snapshot,
        output_config={"effort": config.CLAUDE_EFFORT},
        # If the model declines on a safety false-positive, the API retries on a fallback model.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if response.stop_reason == "refusal":
        raise ReviewError("Claude declined to review this chart (refusal). Try again or check the data.")
    if response.stop_reason == "max_tokens":
        raise ReviewError("Claude's answer was cut off (too long). Try a patient with less data.")
    if response.parsed_output is None:
        raise ReviewError("Claude's answer could not be read as a snapshot.")
    snap = response.parsed_output
    snap.flags.sort(key=lambda f: SEVERITY_ORDER[f.severity])
    return snap


def all_refs(record: dict) -> dict[str, dict]:
    """Map every ref we sent to Claude -> its record."""
    index = {}
    for key in ("labs", "imaging", "other_reports", "medications", "allergies", "conditions"):
        for rec in record[key]:
            index.setdefault(rec["ref"], rec)
    return index


def verify_flag(flag: Flag, index: dict[str, dict]) -> tuple[list[dict], list[str]]:
    """Return (records the flag cites that exist, refs that do NOT exist in the data)."""
    found, missing = [], []
    for ref in flag.source_refs:
        (found.append(index[ref]) if ref in index else missing.append(ref))
    return found, missing


def missed_critical_labs(record: dict, snap: Snapshot) -> list[dict]:
    """Labs the EHR flagged critical (HH/LL etc.) that no AI flag cites. Shown as a safety net."""
    cited = {ref for f in snap.flags for ref in f.source_refs}
    return [l for l in record["labs"] if l.get("ehr_flag") in CRITICAL_CODES and l["ref"] not in cited]
