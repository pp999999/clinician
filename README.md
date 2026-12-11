# ED Patient Snapshot (prototype)

A read-only clinical helper for the emergency department. It pulls a patient's labs, imaging
reports and medications from an Oracle Health (Cerner) FHIR server, has Claude review them,
and shows a short list of **flags**, each one linked to the exact chart records behind it.

> ⚠️ **Prototype. Synthetic test data only. Not for clinical use.** Never put real patient
> information into this tool. See [Real patient data](#real-patient-data) below.

![Screenshot](docs/screenshot.png)
*(Screenshot of the layout using the built-in demo patient. The flag text in the picture is sample text, not a live Claude answer.)*

## What it does

1. **Gets the chart data** (read-only, HTTP GET only), from either:
   - a **built-in demo patient** (fictional, works offline), or
   - **Oracle Health's public open sandbox**, which holds synthetic test patients and needs no login.
2. **Claude reviews it** in three areas: labs, imaging, and medications (checked against allergies, the problem list and labs).
3. **Shows flags with their evidence.** Each flag lists the records it is based on. The app then
   **checks those citations itself**: if Claude cites a record that doesn't exist, the flag is
   marked unverified in red.
4. **Safety net:** any lab the lab system marked *critical* that Claude did not cite is listed separately, so nothing critical gets silently dropped.

Without an API key, the app still runs and shows the chart data plus the labs the lab system flagged abnormal.

## How to run it (first time)

You need Python 3.10 or newer. On a Mac, open **Terminal**; on Windows, open **PowerShell**.

1. **Get the code** (once):
   ```
   git clone https://github.com/pp999999/clinician.git
   cd clinician
   ```
2. **Set up a private Python environment and install the parts** (once):
   - Mac / Linux:
     ```
     python3 -m venv .venv
     source .venv/bin/activate
     pip install -r requirements.txt
     ```
   - Windows:
     ```
     py -m venv .venv
     .venv\Scripts\activate
     pip install -r requirements.txt
     ```
3. **Add your Anthropic API key** (once):
   - Go to <https://console.anthropic.com>, sign in (this is a separate account from claude.ai), add a payment method under **Billing**, then open **API Keys** and click **Create Key**. Copy it; it starts with `sk-ant-`.
   - In the `clinician` folder, make a copy of `.env.example` named `.env`, open it in a text editor, and paste the key after `ANTHROPIC_API_KEY=`.
   - The `.env` file is listed in `.gitignore`, so it is never uploaded to GitHub. Never paste the key anywhere else.
4. **Start the app:**
   ```
   streamlit run app.py
   ```
   Your browser opens at <http://localhost:8501>. Pick **Demo patient** or the **Oracle Health sandbox**, then press **Get snapshot**.

**Every time after that:** open Terminal/PowerShell, `cd clinician`, activate the environment
(`source .venv/bin/activate` or `.venv\Scripts\activate`), then `streamlit run app.py`.
Press `Ctrl+C` in the terminal to stop it.

**Cost:** each Claude review is one request to Claude Opus 5.5. For the demo patient that is roughly
5 to 15 cents; patients with long histories cost more. You can set a monthly spend limit in the Anthropic Console.

## Sandbox patients

The Oracle Health open sandbox base URL is
`https://fhir-open.cerner.com/r4/ec2458f2-1e24-41c8-b71b-0e701af7583d`.
The app lists `12724066` (Nancy Smart), a test patient from Oracle's documentation. Test patient
IDs can change; Oracle's developer docs list current ones. Many sandbox patients have sparse or odd
data, which is why the built-in demo patient exists.

## How the code is organized

```
app.py                     the web page (Streamlit)
snapshot/
  fhir_client.py           gets data from a FHIR server, or the demo file (read-only)
  normalize.py             turns FHIR records into small rows, each with a "ref" like Observation/123
  reviewers.py             the labs / imaging / medications reviewers: instructions + which data each needs
  agent.py                 the Claude call, the flag format, and the citation checks
  config.py                settings (model, limits, server address)
sample_data/demo_patient.json   the fictional demo patient (FHIR Bundle)
scripts/make_demo_data.py  regenerates the demo patient
tests/                     automated tests (run with: pytest)
```

### Path to the multi-agent design

Today, all three reviewers run in **one** Claude request. That is cheaper, faster and easier to
check while we learn what good output looks like. The reviewers are already separate objects in
`reviewers.py`, each with its own instructions and its own slice of the data. The next step is:

1. Run each reviewer as its own Claude call (in parallel), each returning flags in the same format.
2. Add an orchestrator that merges, de-duplicates and ranks the flags and writes the one-line summary.
3. Keep the same citation check and critical-lab safety net on the merged result.

It is worth doing once we have a set of test patients to measure against, so we can tell whether
splitting actually finds more real problems or just costs more.

## Real patient data

This prototype must only see synthetic data. Before any real PHI is involved you would need, at minimum:
a Business Associate Agreement (BAA) with Anthropic (and an API setup that is covered by it), approval from
the hospital/DHA privacy and security offices, an authorized connection to the production EHR
(not the open sandbox), and a review of FDA clinical decision support rules for how flags are worded and shown.

## Settings

Optional lines in `.env`:

| Setting | Default | What it does |
|---|---|---|
| `SNAPSHOT_MODEL` | `claude-opus-5-5` | Which Claude model reviews the chart |
| `SNAPSHOT_EFFORT` | `high` | How hard Claude thinks (`low`, `medium`, `high`, `xhigh`, `max`) |
| `FHIR_BASE_URL` | Oracle open sandbox | Which FHIR server to read from |
| `MAX_LABS` | `200` | Most recent lab results sent to Claude |
