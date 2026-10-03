# Rating training and continuation handoff

## Current presentation and accepted maintenance boundary — 2026-10-03

The application stores append-only human feedback but does not currently retrain itself. The
current analysis path can persist structured evidence with rating/confidence unknown.

The product direction has changed from “collect hundreds of labels first” to **bootstrap first,
personalize later**. Cookie Fresh must become useful at zero labels through static hardware/family
knowledge, same-city market observations, conservative quick-sale/margin ranges, versioned
defect/cost policy, explainable deal bands, and summary-first candidate selection.

Canonical design:
- `DEAL_RANKING_ALGORITHM_V1_DRAFT.md`
- `COOKIE_FRESH_KNOWLEDGE_V1_EXPANDED_DRAFT.md`
- `../resources/deal_policy.v1.json`
- `../resources/hardware_catalog.v1.json`
- `LOGIC_AUDIT_2026-09-28.md`

The design drafts explain the accepted deterministic evaluator; policy/catalog assets are
validated runtime inputs. Stages 7–9 support immutable datasets, manual offline training,
artifact selection/rollback and optional within-band personalization. There is no automatic
training or activation. PROJECT_CONTEXT.md records the exact accepted boundaries.

## What “Мои оценки” does today

The screen stores append-only decisions: `hot`, `potential`, `ordinary`, and `bad`.
Each event has a reason and optional notes. The newest event is the current human label while
history remains auditable.

The visible progress toward 300 labels remains a **robust future evaluation target**, not a
prerequisite for Cookie Fresh to rank deals. A first experimental personalization may be evaluated
after roughly 50 varied, high-quality labels; about 300 current varied labels remains a preferred
target for a more reliable evaluation.

Do not ask the user to clear every collected listing merely to create training data. Prefer
high-information examples: disagreements, close decisions, new hardware classes and convincing
false positives.

## Bootstrap learning versus personal learning

Allowed bootstrap evidence:
- same-city active asking prices with sufficient hardware evidence;
- detail/OCR-confirmed hardware at higher evidence weight;
- sufficiently complete user-confirmed sold deals;
- static hardware/family/risk priors.

Not allowed in v1:
- treating disappearance as a sale or time-to-sale signal;
- automatically pooling different cities;
- promoting the current three seed deals into live comparables without city, actual sale-time and
  sufficient hardware metadata;
- feeding Cookie Fresh's own predicted label back as training truth.

## Historical proposed self-service calibration work

This older proposal does not authorize new UI or change accepted Stages 7–9.

After bootstrap deal intelligence is implemented and accepted:

1. Add **Создать пакет для обучения**: versioned UTF-8 JSON + CSV + README + SHA-256 manifest.
2. Split calibration/evaluation by listing identity and time, never random observation rows.
3. Store accepted learned policy as validated human-readable data with schema/data fingerprints,
   metrics, version, preview, rollback and retained previous policy.
4. Only then consider opt-in local recalibration using human labels only and untouched holdout
   acceptance.

## Collector dependency

Protocol 1.0 cannot globally pre-rank because it returns a detail disposition immediately for each
summary. The accepted Protocol 2.0 implementation collects/acks summaries, finishes the summary phase, receives an ordered desktop
detail plan, opens only planned details, and negotiates an explicit contract/build capability during
handshake so stale cached extensions are rejected before a run.

The live mixed-version issue was fixed operationally by reloading the unpacked extension on
`chrome://extensions`; future compatibility must be enforced in protocol.

## OLX and retention boundaries

Deal intelligence may improve selection **inside** the configured/approved navigation budget. The
submitted provisional envelope is one search/category page per run and at most 10 new/changed
detail pages. Multiple configured cities rotate one city/search per run rather than multiplying search pages.
The owner removed the OLX approval/reference gate; this does not increase the budget.

Any summary-market storage containing source title/URL/location is source evidence and follows the
same configured retention/redaction rules.

## Moving to another computer

Use `OPERATIONS.md` and `FRESH_WINDOWS_HANDOFF.md`. After replacing application binaries,
reload the unpacked extension on `chrome://extensions`. Read `CURRENT_STATE.md` first on
continuation.
