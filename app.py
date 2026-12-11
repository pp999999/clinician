"""ED Patient Snapshot - the web page.

Start it with:   streamlit run app.py
"""
import json

import anthropic
import pandas as pd
import requests
import streamlit as st

from snapshot import config
from snapshot.agent import ReviewError, all_refs, missed_critical_labs, run_review, verify_flag
from snapshot.fhir_client import DemoSource, FhirClient
from snapshot.normalize import ehr_flagged_labs, normalize_all

st.set_page_config(page_title="ED Patient Snapshot", page_icon="🩺", layout="wide")

SEVERITY_STYLE = {
    "critical": ("🔴", "error"),
    "high": ("🟠", "warning"),
    "moderate": ("🟡", "info"),
    "low": ("⚪", "info"),
}
# A synthetic patient from Oracle Health's open sandbox docs. Test IDs can change; see the README.
SANDBOX_PATIENTS = {
    "12724066 - Nancy Smart (sandbox test patient)": "12724066",
    "Other (type an ID)": "",
}

st.warning("**Prototype. Synthetic test data only. Not for clinical use.** "
           "Never enter real patient information.", icon="⚠️")
st.title("🩺 ED Patient Snapshot")

# ---------- Sidebar: choose a patient ----------
with st.sidebar:
    st.header("Patient")
    source = st.radio("Data source", ["Demo patient (offline)", "Oracle Health sandbox (live)"])
    patient_id = None
    if source.startswith("Oracle"):
        choice = st.selectbox("Sandbox patient", list(SANDBOX_PATIENTS))
        patient_id = SANDBOX_PATIENTS[choice] or st.text_input("Patient ID")
        st.caption(f"Server: `{config.FHIR_BASE_URL}`")
    use_ai = st.checkbox("Run Claude review", value=config.has_api_key(),
                         disabled=not config.has_api_key(),
                         help="Needs an Anthropic API key in your .env file. Without it you can still browse the data.")
    if not config.has_api_key():
        st.info("No API key found, so only the raw chart data will be shown. See the README to add one.")
    go = st.button("Get snapshot", type="primary", width="stretch")


def load(source: str, patient_id: str | None):
    if source.startswith("Demo"):
        return DemoSource().fetch_patient_data()
    return FhirClient().fetch_patient_data(patient_id)


if go:
    st.session_state.clear()
    try:
        with st.spinner("Pulling chart data..."):
            raw = load(source, patient_id)
    except requests.RequestException as exc:
        st.error(f"Could not load the patient from the FHIR server: {exc}")
        st.stop()
    st.session_state["raw"] = raw
    st.session_state["record"] = normalize_all(raw)
    if use_ai:
        try:
            with st.spinner("Claude is reviewing labs, imaging and medications (this can take a minute)..."):
                st.session_state["snap"] = run_review(st.session_state["record"])
        except (ReviewError, anthropic.APIError) as exc:
            st.session_state["ai_error"] = str(exc)

if "record" not in st.session_state:
    st.write("Pick a patient on the left and press **Get snapshot**.")
    st.stop()

raw = st.session_state["raw"]
record = st.session_state["record"]
snap = st.session_state.get("snap")
p = record["patient"]

st.subheader(f"{p['name']}  ·  {p['age']} y/o {p['sex']}")
st.caption(f"Source: {raw.source_label}  ·  {len(record['labs'])} lab results, "
           f"{len(record['imaging'])} imaging reports, {len(record['medications'])} medications")
for err in raw.errors:
    st.warning(err)
if st.session_state.get("ai_error"):
    st.error(f"Claude review failed: {st.session_state['ai_error']}")

index = all_refs(record)


def describe(rec: dict) -> dict:
    """One readable row per source record, whatever its type."""
    kind = rec["ref"].split("/")[0]
    if kind == "Observation":
        what, details = rec["test"], f"{rec['value']} (ref {rec['reference_range'] or 'n/a'}) {rec['ehr_flag']}".strip()
    elif kind == "DiagnosticReport":
        what, details = rec["report"], rec["conclusion"] or rec["text"][:200]
    elif kind == "MedicationRequest":
        what, details = rec["medication"], f"{rec['dosage']} [{rec['status']}]"
    elif kind == "AllergyIntolerance":
        what, details = f"Allergy: {rec['substance']}", rec["reaction"]
    else:
        what, details = rec.get("condition", ""), rec.get("status", "")
    date = (rec.get("date") or rec.get("authored") or rec.get("onset") or "")[:16].replace("T", " ")
    return {"type": kind, "item": what, "result / details": details, "date": date, "ref": rec["ref"]}


def show_sources(found: list[dict], raw_lookup: dict):
    if not found:
        return
    st.markdown("**Source data in the chart:**")
    st.dataframe(pd.DataFrame([describe(r) for r in found]), hide_index=True, width="stretch")
    with st.popover("Show original FHIR records"):
        for rec in found:
            st.json(raw_lookup.get(rec["ref"], {}), expanded=False)


raw_lookup = {f"{r['resourceType']}/{r.get('id')}": r
              for group in (raw.observations, raw.diagnostic_reports, raw.medication_requests,
                            raw.allergies, raw.conditions) for r in group}

tabs = st.tabs(["⚑ Flags", "Labs", "Imaging", "Medications", "Allergies & problems"])

# ---------- Flags ----------
with tabs[0]:
    if snap:
        st.markdown(f"### {snap.one_liner}")
        for flag in snap.flags:
            icon, _ = SEVERITY_STYLE[flag.severity]
            found, missing = verify_flag(flag, index)
            label = f"{icon} **{flag.severity.upper()}** · {flag.domain} · {flag.title}"
            with st.expander(label, expanded=flag.severity in ("critical", "high")):
                st.write(flag.detail)
                st.markdown(f"*Consider:* {flag.consideration}")
                if missing:
                    st.error("⚠️ This flag cites records that are not in the chart data "
                             f"({', '.join(missing)}). Treat it as unverified.")
                elif not found:
                    st.error("⚠️ This flag cites no source records. Treat it as unverified.")
                else:
                    st.success(f"✓ Verified: all {len(found)} cited records exist in the chart data.", icon="✅")
                show_sources(found, raw_lookup)

        missed = missed_critical_labs(record, snap)
        if missed:
            st.markdown("#### Safety net: critical labs Claude did not cite")
            st.error("The lab system marked these results critical, but no flag above cites them. Review them directly.")
            st.dataframe(pd.DataFrame(missed), hide_index=True, width="stretch")
        if snap.data_gaps:
            st.markdown("#### Data gaps")
            for gap in snap.data_gaps:
                st.markdown(f"- {gap}")
    else:
        st.info("No Claude review for this patient. Showing labs the lab system itself flagged abnormal.")
        flagged = ehr_flagged_labs(record["labs"])
        if flagged:
            st.dataframe(pd.DataFrame(flagged), hide_index=True, width="stretch")
        else:
            st.write("No abnormal-flagged labs.")


def table(rows, empty="None on file."):
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    else:
        st.write(empty)


with tabs[1]:
    if snap:
        st.markdown(snap.labs_summary)
    table(record["labs"] + record["other_reports"])
with tabs[2]:
    if snap:
        st.markdown(snap.imaging_summary)
    if not record["imaging"]:
        st.write("No imaging reports on file.")
    for rep in record["imaging"]:
        with st.expander(f"{rep['date'][:10]} · {rep['report']}"):
            st.markdown(f"**Impression:** {rep['conclusion'] or '(none given)'}")
            st.text(rep["text"] or "(Full report text not available.)")
with tabs[3]:
    if snap:
        st.markdown(snap.medications_summary)
    table(record["medications"])
with tabs[4]:
    st.markdown("**Allergies**")
    table(record["allergies"])
    st.markdown("**Problem list**")
    table(record["conditions"])

st.divider()
st.caption("Decision support only. Every flag must be checked against the source data by a clinician. "
           f"Model: {config.CLAUDE_MODEL}")
