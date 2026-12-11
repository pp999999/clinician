# Co-Attending product spec (v0.1)

Draft v0.1, Dec 11, 2026. The living version is a shared Claude Doc; this file is a snapshot.

## Summary

Co-Attending is a read-only assistant that sits in a small panel inside Oracle Health (Cerner) PowerChart. It reviews an ED patient's labs, imaging and medications and tells the clinician, in a few lines, what deserves a second look. Every item links to its source and shows a green check once the source has been confirmed.

It is built for two moments: the ED workup and the disposition decision. First market is civilian Oracle Health hospitals. Military (MHS Genesis) is not the first market.

Status: draft v0.1, step 1 of the roadmap. A first prototype exists (Python + Streamlit against Oracle's open FHIR sandbox). Its logic is reusable but its screen was too noisy, so this spec resets the UX before more code is written.

## Goals and non-goals

The goal is fewer missed findings with less clicking, not more information on screen.

**Goals**

- Catch results that are abnormal, new or pending and not yet addressed, before the patient leaves the ED.
- Surface incidental imaging findings that need follow-up.
- Flag medication issues relevant to the visit (home meds vs. new orders, renal dosing, anticoagulants, interactions with ED meds).
- Save time: a clinician should read the panel in under 15 seconds.
- Earn trust: every statement is traceable to a record in the chart.

**Non-goals (for now)**

- Writing to the chart: no orders, notes, or result acknowledgement.
- Making diagnoses or disposition decisions. It points out; the clinician decides.
- Replacing existing EHR alerts or pharmacy checks.
- Inpatient, outpatient or sign-out workflows (sign-out is a later item).
- Free-text chat as the main interface.

## Users and moments

The primary user is the ED attending; residents, PAs and NPs use it the same way. Nurses and pharmacists are not v1 users.

| Moment | Trigger | What it shows |
| --- | --- | --- |
| Workup: chart open | Clinician opens the patient's chart | 1 to 5 items worth attention now: critical or trending labs, relevant prior imaging, high-risk home meds |
| Workup: new results | A lab or imaging result posts | Only what changed: "New: troponin 0.08, up from 0.02" |
| Disposition: before discharge | Clinician starts the discharge or admit process | A short checklist: unaddressed abnormals, pending results, incidental findings needing follow-up, med changes to reconcile |
| Sign-out (future) | End of shift | Not in scope for v1 |

The disposition check is the most distinct part of the product. Workup summaries already exist in several tools; a reliable "before you discharge" check is rarer and maps directly to missed-result risk.

## UX principles

The panel is an adjunct to charting, never the focus of the screen.

1. **Small and flush.** A narrow sidebar or corner panel that matches PowerChart's fonts, colors and density. No branding beyond a small name.
2. **Short items.** One line per item, written like a colleague's aside: "K 6.1, not repeated or treated."
3. **Source behind a link.** Each item has a green check (source confirmed) and a link that opens the exact lab, report or med entry. No source text inline.
4. **Few items.** Show at most 5 at a time, ordered by importance. Everything else sits under "More".
5. **Quiet by default.** A badge count, not a pop-up (see Interruption policy).
6. **Clear when there's nothing.** "No unaddressed findings" is a valid, useful result.
7. **Dismiss with one click,** with an optional reason. Dismissals are logged and used to tune thresholds.
8. **No chat box in v1.** Chat invites open-ended questions that are hard to verify.

## Interruption policy (recommendation, not decided)

Recommendation: interrupt rarely, badge by default, and let each site set the thresholds. Alert fatigue is the main way tools like this fail, so the bar to interrupt should be very high.

| Tier | When | How it appears | Example |
| --- | --- | --- | --- |
| Interrupt | Time-critical, likely missed, and the clinician is about to act (for example, discharge) | A CDS Hooks card at the discharge step | Critical K+ never repeated, patient being discharged |
| Badge (default) | Worth a look but not urgent | Count on the panel tab; items wait inside | Incidental 8 mm lung nodule needing follow-up |
| Background | Context, low urgency | Inside the panel only, no badge | Home med list differs from last visit |

Rules that keep interruptions rare:

- Interrupt only at a natural decision point (discharge or admit), never in the middle of a note.
- Never interrupt twice for the same finding in one visit.
- Track the interrupt rate per 100 visits and how often clinicians act on it. If acted-on falls below a set level, the item drops to a badge.

Open points for Tim are listed in Open questions.

## Evidence and verification

No item is shown unless code, not the AI model, has confirmed that its cited source exists and says what the item claims.

1. The model must cite a specific record (a lab result, report, or medication entry by its FHIR ID) for every item.
2. Code checks that each cited record exists for this patient and that the value, date and units match the item's text.
3. Passing items get the green check. Failing items are dropped and logged, never shown with a warning.
4. A rules-based safety net runs alongside the model: any critical lab value the model did not mention is added as its own item.
5. Each item shows its timestamp, so the clinician can tell stale data from new.

The green check means "the source says this", not "this is clinically right". The panel should say so in its help text.

## Safety: what it must never do

These are hard rules. Any build that breaks one does not ship.

- Never write to the chart, place orders, or sign anything.
- Never show a claim without a verified source link.
- Never state a diagnosis, or tell the clinician to admit or discharge.
- Never recommend a specific dose. It may say a dose looks out of range and link the reference.
- Never imply that "nothing flagged" means the patient is safe. Empty-state text says what was checked.
- Never hide or soften a critical value, even if the model judged it unimportant.
- Never show data from another patient. Every call is scoped to the patient in context.
- Never send patient data to a service without a signed BAA, or keep it longer than the visit needs.
- Never fail silently. If data can't load or the model errors, the panel says "Unable to review" rather than looking empty.

## Integration approach

The product is a SMART on FHIR app embedded in PowerChart, with CDS Hooks cards as the optional way to surface it at decision points.

- **SMART on FHIR app (the panel).** Launches inside PowerChart in patient context, using the clinician's own login and permissions. Reads labs (Observation), imaging reports (DiagnosticReport), meds (MedicationRequest, MedicationStatement), problems, allergies and the encounter. Oracle documents how to build, test and provision these apps ([SMART developer overview](https://docs.oracle.com/en/industries/health/millennium-platform-apis/smart-developer-overview), [SMART app provisioning](https://docs.oracle.com/en/industries/health/millennium-platform-apis/msapp/index.html)).
- **CDS Hooks cards (the "+1").** A quiet card at chart open or at discharge says "3 items to review" and opens the panel. This is how it surfaces on its own without a pop-up.
- **Fallback if CDS Hooks isn't available.** The panel stays pinned in a PowerChart tab or sidebar and shows a badge. Oracle's forums show developers still asking about CDS Hooks availability on Millennium ([forum thread](https://forums.oracle.com/ords/apexds/post/cds-hooks-ga-timing-5040)), so this must be confirmed with Oracle before we depend on it.
- **New results.** SMART apps don't get push notifications. v1 re-checks while the panel is open (for example, every few minutes). Event subscriptions are a later option.
- **Development.** Build against Oracle's open sandbox with synthetic patients, then the secure sandbox for SMART launch testing. No real patient data until a hospital pilot with a BAA.

## Architecture

v1 uses one AI reviewer, with a code verifier between it and the screen. Specialist reviewers come later, only if testing shows they help.

```mermaid
flowchart TD
  A["PowerChart<br/>Clinician opens a chart or starts a discharge"] --> B["FHIR read API<br/>Read-only, scoped to this patient and user"]
  B --> C["Data layer<br/>Fetches and normalizes labs, reports and meds"]
  C --> D["Reviewer (one AI agent in v1)<br/>Writes short items, each citing a record ID"]
  D --> E["Verifier (code, not AI)<br/>Drops any item whose source does not match<br/>Adds any critical lab the model missed"]
  E --> F["Panel and CDS card<br/>Up to 5 items, green check, source one click away"]
  F -.-> A
  D -. later, if evaluation shows a gain .-> O
  subgraph Later
    O["Orchestrator merges and ranks"] --- L[Labs]
    O --- I[Imaging]
    O --- M[Meds]
  end
```

The prototype already follows this shape: one model call covers labs, imaging and meds, and the reviewer prompts are kept separate so they can be split under an orchestrator later. The verifier stays in code either way.

## Evaluation approach

Accuracy is measured against synthetic ED cases written by clinicians, before any real patient is involved.

1. **Build a test set.** Start with 30 to 50 synthetic ED cases (chest pain, sepsis, syncope, falls on anticoagulants, AKI, and so on). For each, a clinician writes the answer key: what must be flagged, what may be flagged, and what must not be.
2. **Plant traps.** Include cases with a buried critical value, an incidental finding mentioned only in a report's impression, a pending blood culture at discharge, and cases with nothing wrong.
3. **Score every build.**

| Measure | What it means | Starting target |
| --- | --- | --- |
| Recall on must-flag items | Did it catch what matters? | 95% or higher; 100% for critical values |
| False flags per case | How noisy is it? | 1 or fewer |
| Citation accuracy | Does every item's source say what the item claims? | 100% after verification |
| Panel length | Items shown per case | 5 or fewer |
| Read time | Clinician time to read the panel | Under 15 seconds |

4. **Decide on multi-agent with data.** Split a specialist reviewer out only if it raises recall or cuts false flags on the test set.
5. **Later: silent pilot.** At a partner hospital, run in the background with no display and compare against what clinicians actually did. Targets above are proposals for Tim to adjust.

## Compliance notes

Three issues need a lawyer before any real patient data or sales: HIPAA, FDA, and Tim's own contract. This section is orientation, not legal advice.

- **HIPAA and BAAs.** Each hospital will require a Business Associate Agreement with the company. Every vendor that touches patient data (cloud host, AI model provider) needs one too. The AI provider must be used under a HIPAA-eligible plan with zero data retention.
- **FDA CDS framing.** Software can avoid being regulated as a device if it meets four criteria, including that the clinician can independently review the basis for each item. FDA revised its CDS guidance on January 6, 2026 ([FDA guidance](https://www.fda.gov/regulatory-information/search-fda-guidance-documents/clinical-decision-support-software), [Covington summary](https://cov.com/news-and-insights/insights/2026/01/5-key-takeaways-from-fdas-revised-clinical-decision-support-cds-software-guidance)). Source links support that criterion. Two risks: the revision ties "time-critical" use to the review criterion, so the Interrupt tier needs regulatory review; and the product must not analyze images directly (it reads report text only).
- **Contract and IP.** Tim is a contractor at a military hospital. Before building further, have a lawyer review the contract's IP assignment, outside-work and conflict-of-interest clauses. Build only on personal equipment and time, with synthetic data, and never use MHS data, systems or knowledge that isn't public.
- **Security.** Expect hospital security questionnaires (and later SOC 2) before any pilot. Log access, encrypt data, and keep patient data only as long as needed.
- **Liability.** Carry product liability and errors-and-omissions insurance before a pilot. Contracts should state the tool supports, and does not replace, clinical judgment.

## Phased roadmap

The work is broken into small steps, each ending with something Tim can review before the next starts. No dates are set yet.

| Phase | Work | Gate |
| --- | --- | --- |
| 1. Spec (now) | Goals, UX, safety rules, open questions answered | Tim signs off the spec |
| 2. Mockup | Clickable panel matching the PowerChart look | Tim approves the look |
| 3. Data layer | Sandbox FHIR fetch, plus 30 synthetic test cases | Test cases load cleanly |
| 4. Labs reviewer | First reviewer and verifier, scored on the test set | Meets recall targets |
| 5. Disposition check | Pending results, incidentals, abnormals, med changes | Meets recall targets |
| 6. SMART and CDS Hooks | Launch inside Oracle's secure sandbox | Ready for a pilot site |
| 7. Compliance and business (alongside every phase) | Contract and IP review first, then company, BAAs, FDA framing, security, insurance, a pilot hospital | — |

The contract and IP review should happen before phase 3, since that is where most of the product's code gets written. A sign-out tool would come after phase 6.

## Open questions for Tim

These decisions change the product. The rest of the spec assumes the default shown in brackets.

- [ ] **Interruption.** Should it ever interrupt? If yes, is the discharge step the only place? \[Default: interrupt only at discharge, for critical unaddressed items\]
- [ ] **Which findings may interrupt?** Name the 3 to 5 you'd accept a pop-up for (for example, critical K+ unaddressed, positive blood culture pending at discharge).
- [ ] **Panel shape.** Right-side sidebar or bottom-right corner panel? \[Default: right sidebar, about 320 px wide\]
- [ ] **Workup vs. disposition first.** Which one should the first working version do? \[Default: disposition check, since it's the more distinct product\]
- [ ] **Who sees it.** Attendings only, or residents and APPs too? \[Default: all ED clinicians\]
- [ ] **Item wording.** Plain observation ("K 6.1, not repeated") or a suggestion ("consider repeat K")? \[Default: observation only\]
- [ ] **Test cases.** Can you write or review the first 30 synthetic cases and their answer keys?
- [ ] **Contract review.** When can a lawyer review your contract's IP and outside-work clauses?
- [ ] **First customer.** Do you know a civilian Oracle Health ED that might pilot it?
- [ ] **Name.** Is "Co-Attending" the product name? It may imply more authority than a read-only aid should have.
