# Impact KPI scoring: open questions and domain expert review

**Purpose:** RegTrack gives every regulation an impact score from 0 to 100, built from the eight weighted criteria
below. Three criteria are scored automatically from the regulation's data. The other five depend on our products and
systems, so RegTrack can only give a provisional estimate, which a **domain expert** must review and confirm. This
document lists, for each criterion, which domain expert is required, what they must assess, and the open questions
to be answered before the scoring is final.

## How the score works

- Each criterion is scored **0 to 5** (0 = not applicable, 5 = maximum impact).
- Points per criterion = weight × (score ÷ 5). The eight criteria add up to a total from 0 to 100.
- Impact band: **High ≥ 60**, **Medium 30–59**, **Low < 30**.
- Every score has one of three statuses:

| Status shown in the portal | Meaning | Action needed |
|---|---|---|
| **Automatic** (from regulation data) | RegTrack computed the score from facts it extracted from the regulation: legal status, dates, vehicle categories. | None. The domain expert may still override it if needed. |
| **Provisional estimate** | RegTrack estimated the score from the regulation's topic (e.g. braking, cybersecurity). The real impact depends on our products, which the regulation text does not describe. | **Domain expert review required.** The named expert confirms or corrects the score. |
| **Confirmed by domain expert** | A domain expert set the score in the portal. It replaces RegTrack's score. | None, until the regulation changes. |

The KPI score is shown **next to** the existing rule-based impact classification; it does not yet change status,
alerts or reports.

---

## 1. Criteria, domain expert required, and open questions

| # | Criterion | Weight | What is assessed | How RegTrack scores it today | Domain expert review | Open questions |
|---|---|---|---|---|---|---|
| 1 | **Regulatory / compliance impact** | 20% | Mandatory provisions, approval or certification consequences. | **Automatic.** 5 = binding technical rule with an obligation to come or a re-approval; 4 = binding, type approval; 3 = other technical standard; 2 = draft or general provision; 1 = administrative (registration, licences, fees). | **Not required.** Optional check by the **Homologation / Regulatory Affairs Specialist** for disputed cases. | a) Should a **draft** score 2, or higher so that preparation starts early? b) Should **administrative** rules (fees, registration) score 1, or 0? c) Should a **corrigendum** or minor **amendment** score the same as a new standard? |
| 2 | **Functional safety impact** | 20% | Safety goals, hazards, ASIL-related implications. | **Provisional estimate** from the topic. 5 = braking or safety equipment; 4 = lighting; 3 = electrical/electronic systems (EV, battery, charging, ITS, cybersecurity); 1 = other technical; 0 = not applicable. | **Required: Functional Safety Engineer / Functional Safety Manager (ISO 26262).** Assesses whether the regulation affects safety goals, the hazard analysis and risk assessment (HARA), or the ASIL of affected functions. | a) Should the score follow the **ASIL** of the affected function (e.g. ASIL D = 5, ASIL C = 4, ASIL B = 3, ASIL A = 2, QM = 1)? b) Is lighting correctly a 4? c) Does a change to a safety-related standard always require a safety case update? |
| 3 | **Cybersecurity impact** | 15% | Vulnerabilities, authentication, encryption, security controls. | **Provisional estimate** from the topic. 5 = cybersecurity requirement; 3 = connected/tracking systems; 2 = charging communication; 0 = not applicable. | **Required: Cybersecurity Engineer / Cybersecurity Manager (ISO/SAE 21434, UN R155).** Assesses whether the regulation adds security requirements, changes the threat analysis and risk assessment (TARA), or affects the Cyber Security Management System (CSMS). | a) Should **software update** regulations (UN R156, SUMS) score like cybersecurity? b) Should **data privacy** requirements count under this criterion? c) What score applies when only the documentation, not the product, changes? |
| 4 | **Protocol / interface compatibility** | 15% | Backward compatibility, message structure, API or bus changes. | **Provisional estimate** from the topic. 4 = telematics/ITS; 3 = charging or secure communication; 1 = emission (OBD diagnostics may change); 0 = not applicable. | **Required: System Architect / Network and Communication Architect.** Assesses changes to vehicle networks (CAN, LIN, Automotive Ethernet), diagnostic protocols (OBD, UDS), charging communication (ISO 15118) and backend or telematics APIs. | a) Should OBD/diagnostic changes score higher than 1? b) Should this criterion keep 15% when most regulations score 0 here (see G4)? c) Is backward compatibility with existing vehicles in the field part of this score? |
| 5 | **Architecture / implementation effort** | 10% | ECU software, middleware, BSW, drivers or hardware changes. | **Provisional estimate** from the topic. 3 = electronic systems; 2 = vehicle systems (braking, lighting, emission, EV); 1 = other technical; 0 = not applicable. | **Required: ECU Software Architect, together with the Hardware Lead.** Assesses which ECUs, software layers (application, middleware, AUTOSAR BSW, drivers) and hardware components must change. | a) Should the scale follow effort, e.g. 1 = calibration/configuration change, 3 = software change, 5 = new hardware or ECU? b) Should effort be estimated per product line or once per regulation? |
| 6 | **Verification and validation effort** | 10% | Regression, interoperability, SIL/HIL or retesting. | **Provisional estimate.** 4 = revision needing re-approval; 3 = new obligation; 2 = other technical; 0 = not applicable. | **Required: Verification and Validation (V&V) Lead / Test Manager.** Assesses the test scope: regression, interoperability, SIL/HIL test benches, vehicle testing and homologation (type approval) tests at the test agency (ARAI, ICAT). | a) Should the scale follow test scope, e.g. 1 = desk review, 3 = regression on existing benches, 5 = full homologation retest? b) Should test agency costs and lead times count here? |
| 7 | **Product / platform exposure** | 5% | Number and criticality of affected products, variants, markets. | **Automatic.** 5 = all vehicle categories; 4 = 3 or more in-scope categories; 3 = two; 2 = one; 0 = none. | **Not required today.** If products and variants are counted instead of vehicle categories, the **Product Manager / Platform Manager** must provide the product-to-category mapping. | a) Should this count **our actual products and variants** instead of vehicle categories? b) Should a regulation affecting **several markets** (India, Thailand, Malaysia) score higher? |
| 8 | **Schedule / deployment urgency** | 5% | Time until the applicable deadline, launch or committed deployment. | **Automatic.** 5 = obligation within 6 months; 4 = within 12 months; 3 = within 2 years; 2 = later; 0 = no date. | **Not required today.** If our **product launch dates** are used instead of regulation dates, the **Programme Manager / Project Manager** must provide them. | a) Do these time windows match our development cycle? b) Should an **overdue** obligation (date already passed) score 5? c) Should urgency use the regulation date, our launch date, or the earlier of the two? |

**Summary:** Criteria 1, 7 and 8 (30% of the weight) are automatic. Criteria 2 to 6 (70% of the weight) are
provisional estimates and **require domain expert review** before the score can be relied on.

---

## 2. General questions about the scoring model

| # | Topic | Question | Default used today |
|---|---|---|---|
| G1 | **Scale definition** | Is a 0–5 scale right? If yes, each domain expert should define what 1, 3 and 5 mean for their criterion. | 0–5, meanings as in section 1 |
| G2 | **Impact bands** | Which totals count as High, Medium and Low? | High ≥ 60, Medium 30–59, Low < 30 |
| G3 | **Not applicable** | When a criterion does not apply (e.g. cybersecurity for a wheel-rim rule), should it score 0, or be excluded with the other weights rescaled to 100%? | Scored 0 |
| G4 | **Weights** | Are the weights final? 79% of India's regulations (351 of 444) score 0 on both cybersecurity and protocol (together 30% of the weight), so a purely mechanical regulation can reach at most 70. Is that intended? | 20 / 20 / 15 / 15 / 10 / 10 / 5 / 5 |
| G5 | **Expert assignment** | Are the domain experts in section 3 the right roles? Who is the named person for each? | Not assigned: anyone with portal access can set a score |
| G6 | **Review threshold** | Should every regulation get domain expert review, or only those above a threshold (e.g. provisional score ≥ 30, or High rule-based impact)? | No threshold |
| G7 | **Replace or compare** | Should the KPI score **replace** the current rule-based impact and drive status, alerts and reports, or stay **side by side** during a trial period? | Side by side |
| G8 | **Unit of scoring** | Is each **regulation** scored, or each **change** to a regulation (amendment, new date)? | Each regulation |
| G9 | **Re-review** | When a regulation is amended, should expert scores be kept, or reset to provisional for re-review? | Kept |
| G10 | **AI assistance** | Should the local AI (Qwen) propose the provisional estimates from the regulation text, for experts to confirm? | Not used: estimates come from topic rules |
| G11 | **Traceability** | The portal has no login, so it does not record **which** expert set a score. Is a login and an audit trail (who, when, why) required? | Score, note and time are stored; no user |

---

## 3. Domain experts required

| Criterion | Status today | Domain expert | What the expert must assess | Relevant standards |
|---|---|---|---|---|
| Regulatory / compliance impact | Automatic | Homologation / Regulatory Affairs Specialist (optional) | Whether the regulation is binding, and its type approval and certification consequences | CMVR, AIS, TIS, UN Regulations |
| Functional safety impact | Provisional estimate | **Functional Safety Engineer / Functional Safety Manager** | Effect on safety goals, HARA and ASIL of affected functions; need for a safety case update | ISO 26262 |
| Cybersecurity impact | Provisional estimate | **Cybersecurity Engineer / Cybersecurity Manager** | New security requirements; effect on TARA and the CSMS | ISO/SAE 21434, UN R155, UN R156 |
| Protocol / interface compatibility | Provisional estimate | **System Architect / Network and Communication Architect** | Changes to vehicle networks, diagnostic and charging protocols, backend APIs; backward compatibility | ISO 11898 (CAN), ISO 14229 (UDS), ISO 15118, OBD |
| Architecture / implementation effort | Provisional estimate | **ECU Software Architect with the Hardware Lead** | ECUs, software layers and hardware to change; implementation effort | AUTOSAR |
| Verification and validation effort | Provisional estimate | **V&V Lead / Test Manager** | Regression, interoperability, SIL/HIL, vehicle and homologation testing scope | ISO 26262 Part 4/6, test agency procedures |
| Product / platform exposure | Automatic | Product Manager / Platform Manager (only if products are counted) | Products and variants affected per vehicle category and market | — |
| Schedule / deployment urgency | Automatic | Programme Manager / Project Manager (only if launch dates are used) | Deadlines against product launch and deployment plans | — |

---

## 4. Current results (for reference)

With the defaults above, on 17 November 2026, before any domain expert review:

| Country | Regulations | High | Medium | Low | Rule-based impact today (High / Medium / Low) |
|---|---|---|---|---|---|
| India | 444 | 22 | 285 | 137 | 65 / 297 / 82 |
| Thailand | 16 | 0 | 16 | 0 | 1 / 15 / 0 |
| Malaysia | 15 | 0 | 5 | 10 | 0 / 5 / 10 |

---

## 5. How a domain expert confirms a score: the score dropdown

In the portal, open **Regulations**, click a regulation, and scroll to **"Impact KPIs: NN / 100 (Band)"**. Each of the
eight criteria has a dropdown on the right. It looks like this when you open it:

```
auto: 3   ← the score RegTrack computed (selected by default)
0
1
2
3
4
5
```

| Option | Meaning | What happens when it is selected |
|---|---|---|
| **auto: 3** | Use RegTrack's score. The number shown (here 3) is the computed score. | Nothing is stored; the criterion keeps its status (Automatic or Provisional estimate). This is the default for every criterion. |
| **0** | Not applicable: no impact on this criterion. | Saved as the expert's score; the status becomes **Confirmed by domain expert**; adds 0 points. |
| **1** | Very low impact. | Saved as the expert's score; adds 20% of the criterion's weight. |
| **2** | Low impact. | Adds 40% of the weight. |
| **3** | Medium impact. | Adds 60% of the weight. |
| **4** | High impact. | Adds 80% of the weight. |
| **5** | Maximum impact. | Adds 100% of the weight. |
| **auto: reset** | Shown instead of "auto: 3" once an expert has set a score. | Removes the expert's score; the criterion returns to RegTrack's computed score and status. |

**Points per score** (points = weight × score ÷ 5):

| Score | 20% criterion | 15% criterion | 10% criterion | 5% criterion |
|---|---|---|---|---|
| 0 | 0 | 0 | 0 | 0 |
| 1 | 4 | 3 | 2 | 1 |
| 2 | 8 | 6 | 4 | 2 |
| 3 | 12 | 9 | 6 | 3 |
| 4 | 16 | 12 | 8 | 4 |
| 5 | 20 | 15 | 10 | 5 |

**Example:** for a regulation, RegTrack's provisional estimate for *Cybersecurity impact* (15%) is **auto: 0**, so it
adds 0 points and the total is 37. The **Cybersecurity Engineer** reviews it, finds that the change affects the
over-the-air (OTA) software update path, and selects **5**. The criterion now shows **Confirmed by domain expert**,
adds **15 points**, and the total rises to **52**. Selecting **auto: reset** removes the expert's score and the total
returns to 37.

The selection is saved immediately and stays when the page is reopened.

> **Note on the portal today:** the portal labels the three statuses as **from data**, **estimate** and **team**.
> These correspond to *Automatic*, *Provisional estimate* and *Confirmed by domain expert* in this document.

---

## 6. Where to change things

All weights, bands and scoring rules are in one file, `regtrack/kpi.py`, so the answers to these questions can be
applied in one place. Expert scores are entered in the portal (Regulations → click a regulation → "Impact KPIs" →
score dropdown) and stored in the table `regulation_kpi_scores`.
