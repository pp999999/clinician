"""Tests that run offline, with no API key. Run with:  pytest"""
import json

import anthropic
import httpx2 as httpx  # the HTTP library the anthropic SDK uses

from snapshot import agent
from snapshot.agent import Flag, Snapshot, all_refs, missed_critical_labs, run_review, verify_flag
from snapshot.fhir_client import DemoSource, html_to_text
from snapshot.normalize import ehr_flagged_labs, is_radiology, normalize_all, normalize_lab


def demo_record():
    return normalize_all(DemoSource().fetch_patient_data())


def test_demo_patient_loads():
    rec = demo_record()
    assert rec["patient"]["sex"] == "male"
    assert len(rec["labs"]) == 15
    assert len(rec["imaging"]) == 2
    assert len(rec["medications"]) == 8
    k = next(l for l in rec["labs"] if l["ref"] == "Observation/k-now")
    assert k["value"] == "6.1 mmol/L" and k["ehr_flag"] == "H"
    ct = next(r for r in rec["imaging"] if r["ref"] == "DiagnosticReport/ct-abd-6mo")
    assert "adrenal" in ct["text"]


def test_labs_sorted_newest_first():
    labs = demo_record()["labs"]
    dates = [l["date"] for l in labs]
    assert dates == sorted(dates, reverse=True)


def test_component_observation_is_split():
    bp = {"resourceType": "Observation", "id": "bp1", "status": "final", "code": {"text": "Blood pressure"},
          "component": [{"code": {"text": "Systolic"}, "valueQuantity": {"value": 180, "unit": "mmHg"}},
                        {"code": {"text": "Diastolic"}, "valueQuantity": {"value": 95, "unit": "mmHg"}}]}
    recs = normalize_lab(bp)
    assert [r["value"] for r in recs] == ["180 mmHg", "95 mmHg"]
    assert all(r["ref"] == "Observation/bp1" for r in recs)


def test_radiology_detection():
    assert is_radiology({"category": [{"text": "Radiology"}], "code": {"text": "XR Chest"}})
    assert is_radiology({"code": {"text": "CT Head without contrast"}})
    assert not is_radiology({"category": [{"text": "Laboratory"}], "code": {"text": "Urinalysis, direct"}})


def test_html_to_text():
    assert html_to_text("<p>IMPRESSION:</p><p>No acute&nbsp;findings.</p>") == "IMPRESSION:\nNo acute findings."


def fake_snapshot(refs):
    return Snapshot(one_liner="x", labs_summary="", imaging_summary="", medications_summary="", data_gaps=[],
                    flags=[Flag(domain="labs", severity="high", title="t", detail="d", consideration="c",
                                source_refs=refs)])


def test_verify_flag_catches_made_up_refs():
    rec = demo_record()
    flag = fake_snapshot(["Observation/k-now", "Observation/does-not-exist"]).flags[0]
    found, missing = verify_flag(flag, all_refs(rec))
    assert [f["ref"] for f in found] == ["Observation/k-now"]
    assert missing == ["Observation/does-not-exist"]


def test_safety_net_finds_uncited_critical_lab():
    rec = demo_record()
    # INR 4.9 is marked HH (critical) in the demo data
    assert [l["ref"] for l in missed_critical_labs(rec, fake_snapshot(["Observation/k-now"]))] == ["Observation/inr-now"]
    assert missed_critical_labs(rec, fake_snapshot(["Observation/inr-now"])) == []
    assert len(ehr_flagged_labs(rec["labs"])) >= 10


def test_run_review_sends_valid_request_and_parses_answer():
    """Fake the Anthropic API: check what we send, and that we read the answer correctly."""
    captured = {}
    answer = {"one_liner": "Hyperkalemia and AKI.", "labs_summary": "K 6.1", "imaging_summary": "Effusion",
              "medications_summary": "Interactions", "data_gaps": [],
              "flags": [{"domain": "labs", "severity": "low", "title": "a", "detail": "b", "consideration": "c",
                         "source_refs": ["Observation/na-now"]},
                        {"domain": "medications", "severity": "critical", "title": "K", "detail": "b",
                         "consideration": "c", "source_refs": ["Observation/k-now", "MedicationRequest/lisinopril"]}]}

    def handler(request: httpx.Request):
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": agent.config.CLAUDE_MODEL,
            "content": [{"type": "text", "text": json.dumps(answer)}], "stop_reason": "end_turn",
            "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})

    client = anthropic.Anthropic(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    snap = run_review(demo_record(), client=client)

    body = captured["body"]
    assert body["model"] == agent.config.CLAUDE_MODEL
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert "Observation/k-now" in body["messages"][0]["content"]
    assert snap.flags[0].severity == "critical"  # sorted most severe first
