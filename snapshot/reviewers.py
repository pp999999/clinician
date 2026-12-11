"""The specialist reviewers: labs, imaging, medications.

Today all three run inside ONE Claude request (see agent.py), which is cheaper, faster and
easier to debug. Each reviewer is still defined separately here: its own instructions and
its own slice of the data. When we move to the multi-agent design, each Reviewer becomes
its own Claude call, and an orchestrator merges their findings. Nothing in this file has
to change for that.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Reviewer:
    domain: str              # "labs" | "imaging" | "medications" (matches Flag.domain)
    title: str
    instructions: str
    select: Callable[[dict], dict]   # picks the records this reviewer needs from normalize_all() output


LABS = Reviewer(
    domain="labs",
    title="Lab reviewer",
    instructions="""\
Review the laboratory results.
- Flag results that are critical or clinically important for an ED clinician right now.
- Look at trends when there are repeat values (e.g. creatinine rising from a prior baseline,
  falling hemoglobin). A "normal" value can still matter if it is a big change.
- Note when a lab and a medication interact (e.g. high potassium in a patient on an ACE
  inhibitor) but leave the medication analysis itself to the medication reviewer.
- The `ehr_flag` field is the lab system's own abnormal flag (H, L, HH, LL, A...). Use it, but
  apply clinical judgment: not every flagged value matters, and some unflagged ones do.
- Pay attention to dates: an old abnormal result is less urgent than a new one.""",
    select=lambda d: {"labs": d["labs"], "other_reports": d["other_reports"]},
)

IMAGING = Reviewer(
    domain="imaging",
    title="Imaging reviewer",
    instructions="""\
Review the imaging / radiology reports.
- Pull out acute findings relevant to the ED visit.
- Also flag incidental findings that carry a follow-up recommendation (nodules, masses,
  aneurysms). These are often missed and are a real patient-safety issue.
- Quote or closely paraphrase the radiologist's words. Do not reinterpret the images.
- If a report has no text, say the full report was not available rather than guessing.""",
    select=lambda d: {"imaging": d["imaging"]},
)

MEDICATIONS = Reviewer(
    domain="medications",
    title="Medication reviewer",
    instructions="""\
Review the medication list against the allergies, problem list and lab results.
- Flag significant drug-drug interactions, drug-disease issues, drug-allergy conflicts,
  duplicate therapy, and doses that look unsafe given kidney function or other labs.
- Flag medications that could explain or worsen the abnormal labs.
- Home medications are often recorded as patient-reported or with a "community" /
  "patient specified" category. Inactive/stopped meds matter less but can still be relevant.
- Cite the lab or allergy record as a source too when it is part of the reasoning.""",
    select=lambda d: {"medications": d["medications"], "allergies": d["allergies"],
                      "conditions": d["conditions"], "labs": d["labs"]},
)

ALL_REVIEWERS = [LABS, IMAGING, MEDICATIONS]
