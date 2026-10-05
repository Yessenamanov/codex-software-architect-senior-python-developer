# PROJECT_CONTEXT.md

## 0. Purpose and authority

Project: **Cookie Fresh**

This file is the canonical project context for approved facts, constraints, decisions, current durable state, and the next active outcome.

Authority:
1. latest explicit owner decision;
2. current Project Instructions;
3. this `PROJECT_CONTEXT.md`;
4. other approved project sources.

Actual code, Git state, tests, packaged artifacts, deployment and live behavior override stale implementation documentation.

Historical handoff/status/specification documents may remain useful as evidence or chronology, but they are not canonical when they conflict with this file.

Truth labels used when needed:
- **FACT** — evidenced or owner-confirmed.
- **INFERENCE** — reasoned from facts.
- **HYPOTHESIS** — idea to test.
- **UNKNOWN** — not established.

Never publish an inference, hypothesis, stale memory, or historical document as current fact.

---

## 1. Operating model

- **Main/CTO:** ChatGPT.
- **Implementation executor:** Codex.
- **WIP:** 1 material outcome at a time.
- Main/CTO owns product/architecture decisions, task scoping, independent review, release continuity,
  and final `LIVE VERIFIED` status.
- Codex reports are evidence inputs, not acceptance by themselves.
- No commit, push, merge, deploy, release, production-data deletion, or external-system mutation
  without explicit owner authorization.
- Prefer minimal, reversible, evidence-based implementation.
- During development use focused verification first. Broad/full gates are reserved for justified
  release-critical/migration/protocol/shared-core boundaries and should not be repeated without a
  concrete reason that prior broad evidence became untrustworthy.
- Sub-agents are optional: use them only when genuinely separable work or independent high-risk review
  materially improves speed/quality enough to justify cost. Overall WIP remains one outcome.
- Do not add architecture, services, frameworks, databases, analytics, documents, tools, or process
  merely because they are available.
- `Codex Executor` is the preferred execution-discipline skill when installed. Graphify is optional
  navigation/impact tooling, not a prerequisite for project continuation.

## 2. Repository and current Git state

**FACT — current accepted and live-verified Cookie Fresh 0.2.4 product source**

Repository:

`Yessenamanov/codex-software-architect-senior-python-developer`

Active development branch:

`fix/live-chrome-pairing-2026-09-15`

Accepted/committed/pushed Cookie Fresh 0.2.4 product source:

`53da9b2ac7a36dec8d32dd70056c2ba9256057a7`

Parent:

`29f5a3952e1945fe52b538562cdc77510b1ad1be`

Accepted source commit message:

`feat: finalize Cookie Fresh 0.2.4 product pass`

The accepted source commit contains the reviewed Phase B product pass and A2.1 currentness corrective.
Phase C release and installed/live acceptance for this exact source are complete as recorded below.

Current application identities:
- desktop `0.2.4`;
- Chrome extension/client `0.2.5`;
- protocol `2.1`;
- contract `summary-detail-plan-v2`;
- collector build `cookie-fresh-collector-0.2.5-plan-v2`;
- parser `olx.kz-2026-10-03.1`.

Stages 1–10 and personalization Stages 7–9 remain historically accepted/closed as documented below.
Phase A1, A2, A2.1, B and C are CLOSED; Cookie Fresh 0.2.4 is LIVE VERIFIED / RELEASED.

Before every Codex task:
- verify repository, branch and actual HEAD;
- inspect `git status` and relevant diff;
- preserve unrelated/untracked/ignored work;
- do not assume `main` is needed;
- do not create/use a worktree without a concrete reason;
- distinguish the accepted application-source SHA from later docs-only commits.

### Continuation on another Windows computer

The next session/install may occur on a different computer than the previous work PC.
Do not assume local paths, credentials, loaded Chrome extension state, runtime SQLite contents,
or untracked files from the previous machine.

For a fresh developer environment use `docs/FRESH_WINDOWS_HANDOFF.md` plus repository instructions.
For an ordinary application install use the verified GitHub release artifact for the exact accepted
product-source SHA. Personal runtime state/history is not stored in GitHub; restore it separately only
from an authorized private backup when the owner actually wants continuity of that data.

Known old local residue such as `stage4b-*` is machine-local history, not a repository requirement.
Do not delete or recreate it merely because historical docs mention it.

## 3. CI / package evidence

**FACT — Cookie Fresh 0.2.4 final Windows release gate succeeded**

Manual release workflow:

- workflow: `Build Windows Installer to Release`;
- run ID: `37278604994`;
- exact head SHA: `53da9b2ac7a36dec8d32dd70056c2ba9256057a7`;
- event: `workflow_dispatch`;
- final conclusion: `success`.

Required jobs all completed successfully:
- `chrome-extension / Chrome extension / Node 22`;
- `quality / Windows / Python 3.12`;
- `Build verified Windows installer`.

Published prerelease:
`windows-test-53da9b2ac7a36dec8d32dd70056c2ba9256057a7`

Installer:
`cookie-fresh-setup-0.2.4-windows-x64.exe`

Installer SHA-256:
`f0d01e78baa19b7679dfb5208e4f8842a48f3511947d87719393a0f17a90dd72`

Conclusion: `success`. Jobs `quality / Windows / Python 3.12`,
`chrome-extension / Chrome extension / Node 22`, and `Build verified Windows installer` all succeeded.
The owner separately completed upgrade, restart, Chrome pairing, OLX collection, ratings and Telegram
acceptance for the installed 0.2.4 release, as recorded in the Phase C closeout below.

Historical: the 0.2.3 final release gate was run `37122216720` on source
`4168d8a0f598a63fbba086d0c2e2d9e4e57309af`, with installer SHA-256
`4fe94ac39e5fed8e68cac8b383d13366ac39d23cc96910b387b2e7d7cf5f1560`. The prior 0.2.2 release
gate `37109864592` also succeeded. These are historical releases, superseded as current product state
by 0.2.4 above.

Development-branch automatic Actions remain disabled/limited as previously accepted. Do not dispatch
extra workflows without a concrete release/verification reason.

## 4. Product goal

Cookie Fresh helps identify laptop resale opportunities using collected marketplace evidence and deterministic deal analysis.

Primary owner buying objective:
1. fast resale;
2. then maximize profit.

The system must remain useful before personalization/ML exists.

Do not confuse:
- asking price with sold price;
- disappearance of a listing with a sale;
- one city's market with another city's market;
- weak summary evidence with stronger detail/OCR evidence.

---

## 5. Current stage

### Completed

**Stage 1 — hardware understanding**
- CPU/GPU normalization;
- hardware catalog;
- aliases;
- safe model recognition;
- no naive substring matching.

**Stage 2 — market understanding**
- market summaries;
- same-city comparables;
- quick-sale range;
- evidence weighting;
- confidence;
- no automatic cross-city pooling;
- listing disappearance is not treated as sale.

**Stage 3 — deal economics**
- purchase price;
- baseline preparation cost;
- repair/accessory reserves;
- quick-sale value;
- margin low/base/high;
- liquidity;
- confidence;
- hard rejects;
- Hot / Potential / Ordinary / Bad;
- deterministic domain engine.

**Stage 4A — persisted evaluations**
- append-only deal evaluation batches/history;
- Hot/Potential UI reads persisted deal band;
- evaluation refresh on startup / collector success / seller decisions.

**Stage 4B — condition / seller / notifications**
- structured condition evidence;
- current latest snapshot only;
- hard defects require explicit evidence;
- OCR-only hard defect does not hard-reject;
- seller risk from persisted Seller Intelligence;
- Hot transition notifications;
- Windows + Telegram;
- crash recovery / idempotency;
- corrective condition parser accepted.

### Stage 5

**FACT**

Protocol 2.0 summary-first collection is implemented in source.

Corrective commit:

`e8035570a4bd615fa82cd7d7330d1bfa7038c3f5`

Code + CI status:

`ACCEPTED`

Visible Windows + Chrome Protocol 2.0 acceptance:

`PASSED / ACCEPTED`

Owner-confirmed on 2026-09-30; accepted live-run evidence is recorded in section 9.

### Stage 6

Design: `APPROVED / DESIGN COMPLETE`.

Stage 6A deterministic summary pre-ranking: `VERIFIED / PUSHED`.
Accepted source commit: `4a7659ef967bf6b3956e0c544a1d71f2a2658ccd`.
- all eligible summaries are ranked after the summary phase completes;
- exploit pool contains only usable estimates (estimate exists and asking price is known/positive);
  order: margin low descending, margin base descending,
  confidence high/medium/low, comparator A/B/C/D, policy brand preference, discovery order;
- preliminary margins subtract asking price and the existing policy baseline preparation cost;
- exploration: no usable estimate, then ambiguous/incomplete hardware, then any remainder;
  preserve discovery order within each category;
- exploration slots: 2 for budget >=10, 1 for budget 5–9, 0 below 5;
  fill all remaining capacity from unselected candidates in exploration order, without duplicates;
- preliminary economics are ephemeral selection inputs, never final deal bands or notifications;
- targeted local verification: 65 tests passed; corrective Python files pass Ruff;
  production ranker passes strict mypy;
- Protocol 2.0, Chrome, final evaluations, and the navigation/traffic envelope are unchanged.

Owner-locked geography: search only cities explicitly enabled by the owner;
no automatic geography expansion; no nationwide fallback with zero selected cities.
Stage 6A does not change search settings or city selection.

Stage 6B rotation across owner-enabled cities: `VERIFIED / PUSHED`.
Accepted Stage 6B source commit: `08fe190e076b52b137fd165bea96ff445587226d`.
- one run selects exactly one city in the current owner-configured order;
- `collector/state.json` persists `last_successful_city` only after successful completion,
  including zero-result runs; failed, cancelled, and interrupted runs do not advance;
- restart continues after the persisted city; if removed, selection starts at the first enabled city;
- the active run retains its selected city across settings changes;
- run fixation and owner setting updates are serialized; city, URL, filters, price bounds,
  and run options use one current snapshot with lock order `_settings_lock` -> `_state_lock`;
- zero enabled cities fail with a UI-visible configuration error before collection navigation;
- legacy state without the city field remains valid; persistence uses atomic file replacement;
- Stage 6A ranking, Protocol 2.0, Chrome, detail budget, and navigation delay are unchanged.
Stage 6 is `CLOSED`. Stage 7A human-label binding is accepted; ML remains deferred.

### Stage 7

Stage 7A — training-safe human labels: `ACCEPTED / CLOSED`.
Accepted source: `63082d2a87fb977a2e5a96b5c331b1f9298726a7`.
Final local gate: 581 passed, Ruff PASS, strict mypy PASS, git diff --check PASS.
Final CI: run `36835528395`; Python SUCCESS, Chrome SUCCESS, Windows package SUCCESS
(owner/CTO-supplied acceptance evidence).

Historical checkpoint: `e623b577fc2935ecf16bced24ce49b566deca331`,
`wip(stage7a): checkpoint human label binding`.
Independent CTO review found the core architecture sound; corrective/hardening was accepted
with the final source above.
Corrective #1 passed 67 targeted tests; its local changes are preserved.
Combined corrective #1/#2 verification: 101 targeted tests passed, 2 unrelated seller UI tests
deselected; Ruff and strict mypy passed for all 10 touched Python files. Full gate was not run.
Per owner/CTO evidence, GitHub CI run `36718580417` passed Windows / Python 3.12,
Chrome extension / Node 22, and Package Windows application.

The correctives add explicit distribution validation for migrations 0013 and 0014 and a conservative
label freshness guard: latest global evaluation batch, proven current snapshot/current summary run,
current detail title/description/price/currency matching that snapshot (including A -> B -> A),
unchanged summary price/currency/city/hardware/versions/quality and eligibility, seller
type/score/confidence, and current analysis version plus SHA-256 of its stored source JSON.
`condition.source_sha256` is additive immutable provenance; it does not change condition policy.
Checkpoint evidence without the hash is labelable only when analysis was and remains absent;
otherwise the normal evaluation refresh must create fresh evidence. Read and transactional write
use the same guard. A newer batch explicitly rejects the still-displayed old ID; it never substitutes
a newer evaluation. Relabels still append while the displayed evaluation remains valid.

This proves target-input equivalence, not full freshness of other comparables, competing candidates,
elapsed-time effects or settings/assets changed before a new evaluation batch. Seller comparison
proves equality of evaluator inputs, not person identity when a different link has identical values.
JSON formatting/irrelevant attribute changes conservatively invalidate the condition hash.
Migration `0014_current_listing_snapshot.sql` adds nullable
`advertisements.current_snapshot_id REFERENCES listing_snapshots(id) ON DELETE RESTRICT`.
Ingestion persists the exact `_create_snapshot()` result in the same transaction, including reused
rows. For A -> B -> A the pointer returns to original A, even when B has the greater row ID.
Snapshot creation order never establishes current identity. Evaluation and condition selection use
the explicit pointer and verify snapshot/listing ownership; feedback rechecks it transactionally.
After fresh evaluation of final A, labels are available again, including photo-only reversion.

Legacy pointers remain NULL without guessed backfill. Such listings remain visible with historical
data, but are excluded from fresh evaluation inputs and new labels until a real detail observation
sets the pointer. A refresh can therefore omit legacy listings from the latest Hot/Potential results
until reobservation; general listing/history access remains available. There is no MAX(snapshot.id)
fallback. Retention redacts source fields in place;
the pointer remains valid, and reobservation restores/reuses the exact snapshot ID.
Stage 7B — reproducible human-labelled dataset + feature contract: `ACCEPTED / CLOSED`.
Accepted source: `2bcac5a2c205d6261b6093c0ae4bdf9060383f6c`; CTO remote review clean.
CI run `36847329868`: Python, Chrome and Windows package `completed / success`
(one GitHub job check on 2026-10-01).
Read-only immutable sources, latest bound human event per listing, canonical semantic features,
SHA-256 identity and an explicit chronological split. No ML model yet; no UI, migration,
live-ranking change or collector work in this stage.

Stage 7C — first offline personalization trainer: `ACCEPTED / CLOSED`.
Accepted source: `d9593d7993b21de060be419248e591e87be6b799`.
CI run `36856182669`: Python, Chrome and Windows package `completed / success`;
one job-status check on 2026-10-01, including fresh installer lifecycle verification.
One regularized multinomial logistic regression candidate, using optional
`training = ["scikit-learn==1.9.1"]`; candidate inference remains sklearn-free.
No active model, shadow/live inference, UI, ranking, DealBand or notification influence.

Personalization only after bootstrap behavior is accepted:
- learn only from human labels;
- use an untouched identity/time holdout;
- never train on the system's own predictions.

---

## 6. Stage 5 collector contract

Protocol:

`2.0`

Chrome client/package/manifest version:

`0.2.3`

Collector contract:

`summary-detail-plan-v1`

Build identity:

`cookie-fresh-collector-0.2.3-plan-v1`

Required capabilities:
- `summary_phase`
- `ordered_detail_plan`
- `strict_detail_plan`

Expected flow:

`listing_summary`
→ `summary_ack`
→ ...
→ `summary_phase_complete`
→ one ordered `detail_plan`
→ only planned `listing_detail`
→ `listing_accepted`
→ `run_completed`

Stage 5 baseline planner was intentionally simple:
- eligible new/changed summaries;
- discovery order;
- first `max_detail_pages`.

Stage 6A now replaces the desktop selection step with deterministic summary pre-ranking
after all summaries arrive; the strict ordered detail flow above remains unchanged.

---

## 7. Stage 5 corrective behavior

### Ordered detail plan

Desktop coordinator uses explicit plan position.

Example plan:

`A, B, C`

Valid sequence:
- A accepted;
- C rejected as out-of-order;
- B accepted;
- C accepted.

Out-of-order detail:
- must not write to SQLite;
- must not advance plan position;
- must not change counters.

Plan position advances only after successful ingestion.

### Exhaustion semantics

`request_budget_exhausted`
means the real aggregate protective navigation-attempt budget was exhausted.

If a planned detail becomes unavailable after bounded retries while aggregate budget remains:
- stop detail phase at the accepted prefix;
- report `results_exhausted`;
- do not replace it with another listing.

Counters:
- `planned_count` = full issued plan size;
- `detail_count` = details actually accepted.

---

## 8. Stale extension protection

Historical live issue:
- old Chrome service worker could remain loaded after extension files changed;
- desktop and Chrome could then use mismatched semantics.

Current protection:
- stale client/build `0.2.0` / `hunter-collector-0.2.0-plan-v1` must be rejected before `connected=True`;
- old active-tab client/build `0.2.1` / `hunter-collector-0.2.1-plan-v1` is also rejected;
- pre-rebrand client/build `0.2.2` / `hunter-collector-0.2.2-plan-v1` is rejected;
- required current identity is `0.2.5` / `cookie-fresh-collector-0.2.5-plan-v2`;
- pairing token is preserved;
- manifest key / extension ID are preserved.

After updating packaged extension:
1. open `chrome://extensions`;
2. find Cookie Fresh Collector;
3. press **Reload**.

Do not re-pair without evidence that pairing itself is broken.

Historical error:

`SourceContractError: Collector progress target changed during the run`

Known historical cause:
- stale service worker sent old progress semantics.

Do not weaken desktop validation to mask this class of incompatibility.

---

## 9. Accepted Stage 5 visible live run

**FACT — owner-confirmed Stage 5 acceptance: `PASSED / ACCEPTED`.**

- Windows build: accepted source HEAD `e8035570a4bd615fa82cd7d7330d1bfa7038c3f5`.
- Chrome extension: `0.2.1`, Protocol `2.0`.
- City: Ekibastuz.
- Run ID: `3514b4b3c88b4b8b9c6a522ebd325431`.
- Completion: `2026-09-30 12:01:33.863743 +05:00`.
- Summaries persisted: `40`, linked to this run ID.
- `detail_count`: `10`, derived from 10 distinct accepted detail snapshots linked to this run's summaries.
- `processed_count`: `10`, derived from 10 new advertisements with corresponding snapshots.
- Owner-visible UI: completed `10/10`; no visible runtime failure.
- Protocol/contract errors: none recorded for this run.

The issued `detail_plan` and `exhaustion_reason` are not persisted. Post-hoc ordered-plan
reconstruction is therefore unavailable; this is not a Stage 5 acceptance blocker.
Do not reopen Stage 5 or add protocol persistence solely for post-hoc audit.

Temporary search diagnostics were removed after acceptance; collector behavior is restored
to the accepted source baseline. Current Stage 6A status is recorded in section 5.

---

## 10. OLX traffic / collection envelope

Current provisional envelope:
- one category/search page per run;
- maximum 10 detail pages;
- minimum 10 seconds between navigation;
- Collector defaults enabled after extension loading and authenticated pairing; no OLX
  approval/reference/date gate (owner decision, 2026-10-02). Legacy `[olx_approval]` is
  accepted but ignored. Existing explicit enable/disable overrides remain respected.

Multiple configured cities must **not** multiply search pages.

Accepted Stage 6B behavior:
- one owner-enabled city/search per run, rotating only after successful completion.

Owner-locked geography:
- search only cities explicitly enabled by the owner; no automatic geography expansion;
- if only one city is enabled, only that city is searched;
- zero enabled cities cause a clear configuration failure; no nationwide/category-wide fallback;
- Stage 6B rotates across owner-enabled cities while keeping one search page per run;
- Stage 6B is `VERIFIED / PUSHED`; Stage 6 is `CLOSED`.

Do not increase traffic merely to improve ranking.

---

## 11. Owner buying policy

Budget:
- typical range about `40k–150/180k KZT`;
- `180k KZT` is a soft ceiling, not an automatic hard reject.

Priority:
1. fast resale;
2. maximum profit.

Margin guidance:
- `15k KZT net` — clearly interesting;
- `8–10k KZT` can still be profitable, especially if fast and no stronger alternative exists;
- do not automatically classify `8–10k` as Bad.

Old hardware:
- age alone is not a reject reason.

Gaming and office laptops:
- same economic logic;
- compare within appropriate class.

Soft brand preference:
1. Dell
2. Lenovo
3. Asus
4. HP
5. Acer
6. others

HYDRA / no-name brands:
- unfavorable signal, not a substitute for actual economics/evidence.

Condition:
acceptable:
- scuffs;
- scratches;
- weak battery;
- missing charger if economics remain strong.

Meaningful negative:
- missing keyboard key.

Hard reject only with positive explicit evidence of:
- cracked/broken display;
- liquid damage;
- no boot;
- no display;
- severe motherboard/power fault;
- parts only.

Baseline preparation cost:

`10,000 KZT` always.

Minor repair fallback:

usually `+5,000 KZT` per unit when no better known real cost exists.

Known real costs override fallback estimates.

Quick-sale time:
- `<=7 days` — excellent;
- `8–21 days` — normal;
- `>21 days` — worse.

Geography:
- default: Ekibastuz;
- optional: Astana, Almaty, Pavlodar + Aksu;
- no automatic expansion.

v1 comparables:
- same-city only.

---

## 12. Deal bands

### Hot

Strong margin + low risk + liquidity.

### Potential

Any of:
- margin `>=15k`;
- margin `8–15k` with fast expected resale and no stronger option;
- high margin with material uncertainty.

### Ordinary

Positive economics but lower priority.

### Bad

- hard reject;
- or confidently negative economics.

Rule:

`unknown != Bad`

---

## 13. Market and evidence rules

- Asking price is not sold price.
- Quick-sale estimates must be conservative.
- Do not infer sale from disappearance.
- Do not mix cities for v1 comparables.
- Historical seed deals must not automatically enter live market samples.
- Summary-only hardware evidence is weaker than detail/OCR evidence.
- Mutable advertisement-derived GPU projections may become stale and must not become evaluation truth merely because they exist in ads.

---

## 14. Condition evidence rules

Current parser:

`condition-rules-v2`

Current analyzer:

`evidence-first-v4-condition-rules-v2`

`no_boot` and `no_display` are distinct evidence signals, even if later mapped into a shared Stage 3 policy code.

Local negations must be respected, e.g.:
- `не донор`;
- `не на запчасти`;
- `не сломана петля`;
- `не слабая батарея`;
- `не сгорела плата`;
- `не отсутствует клавиша`;
- `не без зарядки`.

A component-level claim such as `корпус без дефектов` is not a global clean-condition claim.

OCR-only hard defect:
- not sufficient for hard reject.

Conflicting evidence:
- lower confidence;
- do not activate hard signal.

---

## 15. Seller Intelligence

Current Chrome contract does not provide a stable seller ID.

Therefore:
- unknown seller remains eligible for review;
- seller risk used in deal evaluation comes from persisted Seller Intelligence;
- do not infer seller identity from display name.

Priority:
1. manual whitelist;
2. manual blacklist;
3. automatic classification.

---

## 16. Notifications

Hot transition creates a durable notification.

Transition rules:
- non-Hot → Hot = notify;
- Hot → Hot = no duplicate;
- Hot → non-Hot → Hot = may notify again.

Idempotency key is tied to the exact evaluation.

Pending Hot notification becomes superseded if:
- listing is no longer Hot;
- seller is no longer eligible.

Windows and Telegram notification text uses:
- asking price;
- quick-sale range;
- margin;
- confidence;
- URL.

Do not use legacy numeric rating as notification truth.

---

## 17. Human labels / future learning

Human labels:
- `hot`
- `potential`
- `ordinary`
- `bad`

Labels are append-only.

Stage 7A reuses `listing_label_events`, `SQLiteRatingFeedbackRepository`, and
`RatingFeedbackPanel`. Migration `0013_human_deal_label_binding.sql` adds nullable
`deal_evaluation_id REFERENCES deal_evaluations(id) ON DELETE RESTRICT` without rebuilding
or backfilling legacy rows. New INSERTs require a matching listing/evaluation; triggers reject
UPDATE, DELETE and REPLACE, including replacement of linked evaluations/batches.

New writes receive the exact displayed evaluation ID. One short `BEGIN IMMEDIATE` transaction
checks current active/seller eligibility, evaluation existence, matching listing identity,
evaluation eligibility/band and supported evidence before appending. A newer evaluation never
substitutes the displayed ID. Relabels append events; latest projection uses event ID order.
All four persisted bands are reviewable. SYSTEM band/price/time and latest HUMAN label are
separate; legacy/unbound labels are marked and unsupported evaluations disable label actions.

Evaluator identity: `stage7a.1.0.0`. Evidence schema participates in the batch input fingerprint,
along with policy/catalog identity and actual evidence. Unchanged pre-Stage7 inputs can produce
their first evidence-bearing batch; subsequent identical Stage7A refreshes deduplicate. Wall-clock
time is not hashed. Float values are rounded to 12 decimal places only for fingerprinting to
avoid recency-weight arithmetic noise; stored aggregates retain their original values. Actual
time-dependent estimate/sample changes can still create a batch. Domain deal outputs are unchanged.

Immutable `deal_evaluations.provenance_json.evaluation_evidence` schema:

```text
schema_version: "1"
candidate:
  listing_id, city_key, asking_price_minor, currency_code,
  economic_currency_code (KZT), price_unit (minor),
  hardware: cpu, gpu, gpu_kind, ram_gb, ssd_gb, brand, family, device_class, exact_model_key
  eligibility_status, snapshot_id, market_run_id, is_gaming,
  known_charger_cost_minor, known_extra_costs_minor,
  summary_parser_version, summary_catalog_version, summary_knowledge_version,
  summary_evidence_quality
condition:
  signals, confidence, source, analyzer_version, parser_version, reason_codes, conflicts
seller:
  risk, risk_source, seller_type, commercial_score, commercial_confidence, confidence_threshold
market_estimate: null OR
  quick_sale_low, quick_sale_base, quick_sale_high, comparator_level,
  physical_comparable_count, effective_sample_size, excluded_outlier_count, market_confidence,
  q50, q80, price_spread_ratio, comparable_listing_ids, level_counts,
  coverage_limited, coverage_reasons, exclusion_counts
```

Evidence is built from the actual candidate, condition/seller projections and estimate used
during evaluation, never reconstructed on click. Unknown scalar fields are null; collection
fields are arrays (count entries are `[code, count]` pairs). Asking price is the evaluator input;
non-KZT source currency is recorded but its asking price remains unknown for KZT economics.
No raw descriptions, HTML, images, photo URLs or duplicated comparable objects are copied.

Counts distinguish all human events, distinct labelled listings, distinct listings with at least
one bound label, latest HUMAN distribution, and legacy/unbound events. Counts retain historical
labels even when a listing is subsequently filtered; reviewable rows retain current eligibility.

Rough calibration guidance:
- `50–100` distinct usable bound listings: initial calibration;
- around `300`: more meaningful personalization.

These are guidance only, never an automatic training threshold. Labels are saved for future
personalization; no model is being trained yet.

Stage 7B dataset contract (internal, read-only; no exporter/trainer/model/UI):
- target = explicit HUMAN label only; system DealBand is never the target;
- all events/relabels for the same listing identity stay in one identity group;
- chronological cutoff; no listing identity appears in both train and holdout;
- features come only from linked immutable evaluation/evaluation_evidence;
- no joins to newer mutable advertisements, market_summaries or sellers for training examples;
- repeated relabels never become independent identities;
- metrics count at most one example per listing under the future fixed dataset rule;
- legacy unbound labels are excluded from training by default.

Selection v1: at/before an explicit UTC cutoff, choose the latest bound human event per listing
by `(labelled_at, event_id)`. No fallback to an older event when the selected evidence is invalid.
Feature schema `PERSONALIZATION_FEATURE_SCHEMA_VERSION = "1"` and selection schema
`PERSONALIZATION_DATASET_SCHEMA_VERSION = "1"` are separate. One pure extractor preserves
canonical categories, minor money units, booleans, missing scalars and sorted generic code tuples.
Malformed/unsupported evidence is excluded with deterministic reason counts; broken evaluation
ownership/eligibility/time binding fails closed. Fingerprint is SHA-256 of canonical JSON containing
both versions and sorted selected examples/metadata/features, excluding cutoff/build time/stats.
Explicit chronological split: train labels `< cutoff`, holdout `>= cutoff`, unique identities and
zero overlap. Stats expose events/unbound/bound/distinct identities/usable/exclusions plus latest
bound and usable human distributions; split stats expose counts, distributions and identity overlap.

The program must remain useful before labels.

Never train on the system's own predictions.

---

## 18. Permanent development verification / CI / tooling policy

Codex works only on the active project branch unless explicitly told otherwise.
Before editing, verify exact branch/HEAD, tracked/untracked state and existing diffs;
preserve unrelated work. WIP = 1, narrow scope, no unrelated cleanup.

### Local verification and accepted pushes

Permanent principle: **LOCAL TARGETED VERIFICATION -> CTO REVIEW -> ACCEPTED DEVELOPMENT
PUSH -> NO AUTOMATIC REMOTE GATE ON DEVELOPMENT BRANCH**.

During implementation/correctives:
- targeted pytest selected from source boundaries and Graphify blast radius when useful;
- Ruff and strict mypy on touched Python scope;
- `git diff --check`.

Do not automatically run full pytest locally. A full local suite requires an explicit CTO
request for unusually high-risk work (difficult migration/integrity work, concurrency,
protocol changes, release-critical runtime work, or a regression targeted tests cannot isolate).
Do not remove regression tests to shorten execution.

Normal lifecycle: implementation -> targeted validation -> CTO review -> local corrective
if needed -> CTO final review -> ONE authorized development commit/push -> no automatic Actions.
Intermediate correctives normally stay local. Another push is justified by a genuine remote-only
failure, not by a habit of pushing every corrective. No commit/push/deploy/release or external
mutation without explicit authorization. Remote Actions require a concrete reason and an
explicit CTO request for a manual gate. Do not repeatedly poll or manually rerun Actions
without a concrete authorized need.

CTO may request a manual remote gate for migration/persistence integrity, collector/protocol
changes, concurrency, dependency or packaging changes, major cross-cutting runtime integration,
unexplained environment-specific failure, a checkpoint after several material stages, or release
preparation. Ordinary isolated model metrics, offline trainer, encoder, artifact metadata,
domain calculations, documentation and isolated UI logic do not require Actions merely because
they were pushed. The full gate remains mandatory before release/final acceptance.

### Graphify: standard local tool, selective use

Installed locally: `graphifyy 0.9.63`, Codex `$graphify` skill, multi_agent enabled.
Manual refresh: `graphify update .` from the repository root.
Use it for architecture discovery, dependency/call paths, blast radius, affected tests,
fan-in/fan-out hotspots, cycles/coupling, and existing abstractions before adding new ones.

Refresh when:
- starting a materially cross-cutting stage;
- accepted code changed architecture since the previous graph;
- persistence/runtime/model/UI boundaries are about to be connected;
- blast radius is unclear;
- CTO explicitly requests it.

Do not refresh for tiny bug fixes, text/docs, isolated tests, formatting or every corrective.
Graph output is navigation evidence, not authority for business rules, product decisions,
Hot/Potential semantics, traffic policy, economics or exact runtime behavior.
Project authority, source/code/tests/runtime remain canonical.

Never reinstall merely for a task, add Graphify to CI, use hosted Graphify or install automatic
git hooks. Generated `graphify-out/` and `.graphify/` artifacts remain local, ignored and
uncommitted; inspect Git status before any authorized checkpoint.

### Selective development CI

All three development workflows restrict automatic `push` events to `main` only, with the
existing native `paths` filters. Pushes to `fix/live-chrome-pairing-2026-09-15` and other
development/feature branches start none of these workflows. Path-sensitive `pull_request`
validation remains enabled; a PR event may still run relevant gates after a development push.
Workflow YAML owns the exact path lists.
No third-party changed-files action or dependency-detection framework.

- `.github/workflows/ci.yml` (`CI`): full Python SOURCE gate for `src/**`, `tests/**`,
  `pyproject.toml`, `config/**`, `resources/**`, `protocol/**`, `packaging/**`, Python/PowerShell
  scripts and all current workflow definitions. Extension `package.json`, manifest,
  `src/protocol.ts` and `src/olx_extractor.ts` are included because Python identity/schema
  regression tests consume them. Markdown within these trees is excluded.
  Preserve UTF-8 validation, compile, FULL pytest, Ruff, strict mypy, wheel build and wheel/runtime
  asset validation. Quality installs `[notifications,training,dev]`.
- `.github/workflows/chrome-extension.yml`: Chrome install/typecheck/build/tests for
  `extension/chrome/**`, `protocol/**`, desktop `infrastructure/collector/**`,
  `infrastructure/olx/image_urls.py`, `application/collector_*.py`,
  `application/summary_detail_plan.py`, `config/models.py`, root `config/default.toml`,
  `pyproject.toml` and its own workflow. Markdown is excluded. These are extension,
  transport/schema/handshake, message orchestration and collector settings boundaries;
  unrelated personalization/ML does not run Chrome.
- `.github/workflows/windows-package.yml`: fresh development package for dependency metadata,
  `packaging/**`, default config, `resources/**`, `_bundled/**`, migrations, OCR adapters,
  Python config/runtime paths, package `__init__.py`/version/build identity,
  desktop `main.py`/`desktop_lifecycle.py`, `application/first_run.py`/`chrome_extension_setup.py`,
  explicit build/distribution/installer/OCR preparation/validation/smoke scripts,
  embedded `extension/chrome/**` and Windows package/release workflow definitions.
  Markdown is excluded. No blanket `src/**`, tests or ordinary domain/metrics/offline-trainer
  trigger. Package installs `[notifications,ocr,package]`, without the training extra.
  Development package success alone is not final installer/release acceptance.

Docs-only main pushes/PRs (including `PROJECT_CONTEXT.md` and ordinary Markdown) run none of
these expensive gates. Runtime JSON/config/assets remain path triggers even though textual.
Selective SOURCE/Chrome workflows can be absent on irrelevant commits; do not configure
path-skipped workflows as unconditional required PR checks. Native GitHub diff limits may cause
conservative extra runs or omit paths in very large changes; use deliberate full validation
for such stages rather than relying on a selective run.

### Manual escape hatches and full release gate

Every development workflow supports `workflow_dispatch` independent of path filters.
Python and Chrome also support `workflow_call`, so release checks reuse the same canonical jobs.

Final installer acceptance: manually dispatch `.github/workflows/release-windows.yml` on the
requested ref. Both FULL Python and Chrome gates must succeed before a fresh Windows build,
distribution/build-identity/OCR validation and installer lifecycle smoke. Then upload installer,
hash, build manifest and release metadata. Failure lifecycle logs are retained.

Publishing an authorized prerelease: `.github/workflows/build-windows-release.yml` has the
same full prerequisites and fresh package checks, then publishes verified GitHub Release assets.
Neither final workflow runs automatically after ordinary `CI` on main; the previous
`workflow_run` chain would rebuild every ordinary Python change and is removed.
Reusable calls and checkouts use the caller's source revision; release validation and installer
come from the same SHA. Selective CI NEVER substitutes for the full final release gate.
No manual dispatch/publication is authorized merely by implementing a stage.

After three materially similar failures, stop repeating the same hypothesis, inspect
assumptions/environment, and choose a different diagnostic path.

---

## 19. Installed build history

The last earlier live-tested Windows build was based on:

`b1bfc319febd1d4db89131245f16afe1b9010fc1`

Installer tag:

`windows-test-b1bfc319febd1d4db89131245f16afe1b9010fc1`

That build belongs to the old Protocol 1 era and is not sufficient for Stage 5 acceptance.

The accepted Stage 5 visible run used the Windows build from the current corrective HEAD;
see section 9 for its accepted live evidence.

---

## 20. Current release-state ledger

Historical ledger as of 2026-10-02 (Cookie Fresh candidate is not released):

- Stage 1: `ACCEPTED`
- Stage 2: `ACCEPTED`
- Stage 3: `ACCEPTED`
- Stage 4A: `ACCEPTED`
- Stage 4B: `ACCEPTED`
- Stage 5 source: `IMPLEMENTED`
- Stage 5 local/CI gates: `VERIFIED`
- Stage 5 branch: `PUSHED`
- Stage 5 Windows package job: `SUCCESS`
- Stage 5 visible Windows+Chrome acceptance: `PASSED / ACCEPTED`
- Stage 6 design: `APPROVED / DESIGN COMPLETE`
- Stage 6A pre-ranking: `VERIFIED / PUSHED`
- Stage 6B city rotation: `VERIFIED / PUSHED`
- Stage 6B accepted source: `08fe190e076b52b137fd165bea96ff445587226d`
- Stage 6: `CLOSED`
- Stage 7A checkpoint: `PUSHED` (historical)
- Stage 7A checkpoint source: `e623b577fc2935ecf16bced24ce49b566deca331`
- Stage 7A checkpoint CI: run `36718580417`, Python / Chrome / Windows packaging `SUCCESS`
- Stage 7A core architecture: `CTO REVIEW SOUND`
- Stage 7A: `ACCEPTED / CLOSED`
- Stage 7A accepted source: `63082d2a87fb977a2e5a96b5c331b1f9298726a7`
- Stage 7A final local gate: 581 passed, Ruff PASS, strict mypy PASS, git diff --check PASS
- Stage 7A final CI: run `36835528395`, Python / Chrome / Windows package `SUCCESS`
- Stage 7B dataset + feature contract: `ACCEPTED / CLOSED`
- Stage 7B accepted source: `2bcac5a2c205d6261b6093c0ae4bdf9060383f6c`
- Stage 7B CI: run `36847329868`, Python / Chrome / Windows package `SUCCESS`
- Stage 7C offline logistic trainer: `ACCEPTED / CLOSED`
- Stage 7C accepted source: `d9593d7993b21de060be419248e591e87be6b799`
- Stage 7C CI: run `36856182669`, Python / Chrome / Windows package `SUCCESS`
- CI/tooling optimization: `ACCEPTED / CLOSED`; final accepted source
  `659bd620312ab4d6c917dc267e13032b61707132`; development-branch
  automatic Actions `DISABLED / VERIFIED`
- Stage 7D: `ACCEPTED / CLOSED`; source `7216ee9dbc4432cb7e7d843c77d2569e1fe7050f`
- Stage 7: `CLOSED`
- Stage 8A: `ACCEPTED / CLOSED`; source `504b53be7c9e9dcbcfe7a89e19c1141dad6c86a8`
- Stage 8B: `ACCEPTED / CLOSED`; source `7e65760696627583ed18167998d3e5f33f6eeaf0`
- Stage 8: `CLOSED`
- Stage 9: `ACCEPTED / CLOSED`; source `4562613874c36d94b20a48f54e2d69ee57abbd0d`
- Stage 10: source/release automated gate passed at `560209ae674479c2be7c48544388cddf305f9e92`;
  final acceptance `PENDING` corrective review and new installed verification
- Ranking: default OFF, explicit within-band opt-in only; DealBand / notification / traffic
  influence: `NONE`; no automatic activation

Stage 5 visible acceptance is complete. This does not authorize a new deployment or release.

---

## 21. Known unknowns / do not assume

**UNKNOWN unless freshly verified:**
- user's current locally installed Windows build version;
- user's currently loaded Chrome service-worker instance;
- local tracked/untracked state on the user's machine beyond GitHub branch state;
- changes to local SQLite contents after the accepted live run recorded in section 9;
- current local configured cities/searches unless observed during acceptance;
- any OLX permission beyond the documented provisional restrictions.

Do not infer these from repository defaults or old screenshots.

---

## 22. Current project status

Phase A1, A2, A2.1, B and C are `CLOSED`; Cookie Fresh 0.2.4 is `LIVE VERIFIED / RELEASED`.
The accepted source is commit `53da9b2ac7a36dec8d32dd70056c2ba9256057a7` on
`fix/live-chrome-pairing-2026-09-15`. The final release workflow and owner/live acceptance are
recorded in section 3 and the Phase C closeout below. No active release or acceptance task remains.

### Historical Stage 10 and collector corrective evidence

The source/installed facts below describe prior stages and are not Cookie Fresh release evidence.

Reuse existing local artifact selection/rollback, persisted training/holdout metadata and
read-only prospective HUMAN shadow health. Ranking is default OFF; an explicit local settings
save applies after restart and does not reconfigure the Stage 8B repository during a run.
Selection alone never enables ranking. Corrupt optional state never repairs selection automatically.
No training UI or training-library package dependency; maintenance remains a source operation.
Application corrective candidate version: 0.2.1 (released test build 0.2.0);
existing stable installer AppId/data paths remain.
Explanation remains an internal capability; no mutable feature reconstruction UI.

Final release plan:
SOURCE/UI ACCEPTANCE
-> one accepted Stage 10 commit/push
-> ONE manual full Windows release workflow (`.github/workflows/build-windows-release.yml`)
   on the exact accepted Stage 10 SHA
-> owner fresh-install/live acceptance
-> Stage 10 CLOSED / project release accepted.

Do not dispatch both release workflows without a later concrete CTO reason.
Local source verification does not close Stage 10 or authorize commit/push/Actions/release.
Stage 10 local evidence: 255 Graphify-guided targeted regression cases passed; after the final
TOML newline fix, 51 focused UI/settings/startup/dependency cases passed. Offscreen Dashboard
creation, all-tab navigation, corrupt-state isolation and shutdown passed, including an isolated
interpreter blocking training libraries and trainer imports. Rendered personalization and corrupt
state screenshots were inspected. Ruff and strict mypy passed on all 20 touched Python/test files;
git diff --check passed. Graphify updated once (4007 nodes, 11018 edges); old inaccessible residue
and missing SQL-parser warnings remain bounded, with affected SQL verified in source.
No full pytest, commit/push, Actions, Chrome build, installer, OLX or release workflow was run.

**Stage 9**: `ACCEPTED / CLOSED`; accepted source
`4562613874c36d94b20a48f54e2d69ee57abbd0d`.

Explicit application entry point:
`RetrainPersonalizationManually(repository, store).execute(dataset_cutoff=..., split_cutoff=...)`.
The repository is the accepted `SQLitePersonalizationRepository`; the store uses
`RuntimePaths.application_data`. One immutable HUMAN history snapshot feeds the accepted
Stage 7B builder and chronological split, Stage 7C trainer, Stage 7D artifact serialization/save.
The result identifies the durable candidate ID, accepted training result (fingerprint, counts,
readiness, HUMAN holdout distribution, baseline/candidate metrics), selected ID, comparison
status/metrics/deltas, and descriptive data-growth/target-distribution indicators.
Artifacts retain the existing content-addressed schema and filesystem location.
No candidate save calls select; promotion/rollback remain explicit existing store operations.

Comparison uses the same current immutable chronological holdout, each model's frozen encoder
and pure `PersonalizationCandidate.predict`, never shadow probabilities. Only compare when
current split cutoff >= selected artifact's persisted training split cutoff (TRAIN < cutoff;
HOLDOUT >= cutoff). Conservatively reject possible selected-TRAIN listing reuse from earlier
bound HUMAN events, including later relabels of the same evaluation/listing. Missing or invalid
temporal metadata => NOT COMPARABLE. Earlier current cutoff => NOT COMPARABLE. Missing,
corrupt or incompatible selected state leaves the saved candidate intact and reports UNAVAILABLE;
selection is not repaired or modified. Empty holdout metrics/deltas remain None.
No winner, recommendation, thresholds, automatic promotion/selection/rollback/enablement.

`EvaluateProspectiveShadowHealth(repository).execute(artifact_id=..., cutoff=...)` is read-only.
One SELECT joins append-only shadow predictions to explicit HUMAN events by exact artifact ID,
evaluation ID and listing ID. At report cutoff choose one latest HUMAN event per exact evaluation,
ordered by normalized UTC labelled_at then durable event ID; relabels never multiply samples.
Count only predicted_at <= labelled_at <= report cutoff. No mutable listing/market/seller joins,
system DealBand target or personalized-rank target. Reuse canonical accuracy, balanced accuracy,
four-class macro F1/confusion matrix, ordinal MAE and Hot<->Bad catastrophe count/rate.
Zero usable samples => metrics None. Reports never commit caller transactions.

Data-growth indicators compare selected/current train counts, usable HUMAN example count changes,
TRAIN target distributions, split cutoffs and normalized target total-variation distance;
zero-count distribution => None. This is target-distribution change, not full market drift.
Prospective sample counts/metrics are reported separately by the health evaluator.
`PersonalizationCandidate.explain` reuses the exact encoder, contributions, logits and softmax:
canonical prediction, encoded columns/values, per-trained-class contributions/intercept/logit,
top signed contributors with encoder-order tie breaking. Pure, deterministic, sklearn-free,
without repository reads, invented rationale, SHAP/LIME or dependencies.

Retraining is manual only: no startup/collector/label trigger, scheduler, timer, watcher or worker.
Normal startup/ranking/shadow paths import no offline trainer or training libraries.
No UI, new migration/dependency/registry/MLOps, new ranking semantics, DealBand/notifications
or collector/protocol/traffic changes in Stage 9. Stage 9 source is accepted and closed.
Local verification: 304 Graphify-guided regression cases passed; final focused Stage 9/runtime
boundary check passed 49 cases, including three additional cutoff/dataset/split checks.
Ruff and strict mypy passed on all 8 touched Python/test files; git diff --check passed.
Graphify updated once (3923 nodes, 10618 edges); old temporary-directory access and missing
SQL-parser warnings were inspected, with SQL contracts verified directly in source.
No full pytest, GitHub Actions, Chrome build, installer, OLX or release workflow was run.

**Stage 8B**: `ACCEPTED / CLOSED`; accepted source
`7e65760696627583ed18167998d3e5f33f6eeaf0`.

Manual configuration `[personalization] ranking_enabled = false` defaults OFF.
Only an explicit boolean `true` opts in (manual local configuration, applied at startup;
no new UI in this stage). Artifact existence/selection, shadow records and metrics cannot enable it.
The opportunity repository reads the current explicit Stage 7D `selection.json` artifact ID,
validating schema/structure/finite model state and SHA-256 without the synthetic prediction
smoke check. Existing lifecycle and shadow-observer validation retains that check by default.
No selection, corrupt/missing/incompatible artifact or unavailable optional state falls back
to the exact pre-8B deterministic ordering; the opportunity UI remains usable.

`SQLiteDealEvaluationRepository.page_opportunities` consumes only durable Stage 8A records
for the exact current `deal_evaluations.id` plus exact selected `artifact_id` (and listing ID).
The deterministic DealBand remains authoritative: only Hot within Hot and Potential within
Potential are reordered; eligibility, active listing and existing text filters are unchanged.
Preference is `3 * P(hot) + 2 * P(potential) + P(ordinary)` in canonical probability order.
Higher preference ranks first; the entire original deterministic SQL order breaks ties.
The LEFT JOIN revalidates prediction schemas, finite normalized probabilities and canonical
argmax. Window counts require complete valid coverage of the entire filtered band/query scope.
Incomplete coverage => deterministic fallback for every row in that scope; no fabricated scores.
Coverage/order share one SQLite statement snapshot before LIMIT/OFFSET: global pagination,
including search, has one stable total order for unchanged selection/evaluation/query state.
`count_opportunities` is unchanged. No fresh inference or feature reconstruction in read paths;
no sklearn/trainer import. No DealBand, economics, QuickSale, HUMAN target, dataset, notification,
summary pre-ranking, collector/detail plan/protocol, city or OLX traffic changes.
No automatic activation, promotion or retraining. Stage 8B is closed; Stage 9 maintenance is manual.
Local verification: 276 Graphify-guided targeted tests passed, including 32 Stage 8B cases,
offscreen Qt paging and isolated startup wiring; two startup tests rechecked after typing cleanup.
Ruff and strict mypy passed for all 8 touched Python/test files; git diff --check passed.
No full pytest, GitHub Actions, Chrome build, installer, OLX or release workflow was run.

**Stage 8A**: `ACCEPTED / CLOSED`, accepted source
`504b53be7c9e9dcbcfe7a89e19c1141dad6c86a8`.
The existing evaluation worker observes the latest persisted immutable batch after deterministic
refresh and notification reconciliation, including unchanged batches on restart. Only eligible
evaluations without a record for the explicitly selected Stage 7D artifact are observed.
The shared Stage 7B extractor consumes persisted evaluation scalars plus exact
`provenance_json.evaluation_evidence`; no reconstruction from mutable listing/seller/market data.
Migration `0015_shadow_predictions.sql` adds append-only `personalization_shadow_predictions`:
exact evaluation/listing/artifact identities, artifact/feature schema versions, predicted class,
Hot/Potential/Ordinary/Bad probabilities and UTC prediction time. Unique key is
`(artifact_id, deal_evaluation_id)`; historical predictions cannot be updated/deleted/replaced.
No selection skips cleanly. Missing/corrupt/incompatible selection/artifact, invalid evidence,
prediction or storage errors are logged at the optional observer boundary and cannot replace
deterministic results. One validated model is reused per observation run. Pure model contracts
live outside the offline trainer; runtime inference imports no trainer or training libraries.
Future comparison joins explicit HUMAN events and shadow records by exact evaluation ID.
Only HUMAN labels remain training targets. Stage 8A observation itself has no UI, ranking/order,
DealBand, notification or collector/protocol/traffic influence, retraining or automatic activation.
Stage 8B consumes these frozen results only through the opt-in read-side boundary above.

Accepted Stage 7C source behavior (closed at `d9593d7993b21de060be419248e591e87be6b799`):

Consume the accepted Stage7B dataset and independent chronological split unchanged.
Encoder v1 fits numeric median imputation (all missing -> zero), population standardization,
and sorted categorical vocabularies on TRAIN only. Numeric/boolean missing indicators and
categorical missing/unknown buckets are explicit; multi-hot codes reuse known evidence-v1 codes.
CPU/GPU raw names, family and exact_model_key remain semantic fields but are excluded from
the matrix to limit identity memorization with small training sets.
Fixed v1 sklearn parameters: lbfgs, L2 (l1_ratio=0), C=1, tol=1e-8, max_iter=2000,
random_state=0, fit_intercept=True, class_weight=None; one native thread during fitting.
Two-class train uses sklearn binary logistic; >=3 classes use multinomial loss.
Output order is explicitly Hot/Potential/Ordinary/Bad; classes absent from train get probability 0.
Candidate state is immutable encoder statistics/categories and learned coefficients/intercepts;
pure prediction reuses that encoder, without a mutable estimator, DB joins or pickle persistence.
Majority HUMAN baseline uses TRAIN labels only, canonical tie-break, same untouched holdout.
Metrics: accuracy, balanced accuracy over human-present classes, macro F1 over all four classes
(absent F1=0), canonical confusion matrix, absolute ordinal distance, Hot<->Bad count/rate.
Empty holdout returns no metrics. Technical minimum is two train identities/classes; guidance
is technical_only <50, initial_calibration 50-299, meaningful_personalization >=300, never promotion.
Trainer/encoder versions are "1"; metadata records dataset fingerprint, split, parameters
and sklearn/NumPy/SciPy versions, without wall clock. Offline fitting uses optional
`training = ["scikit-learn==1.9.1"]`, installed by quality CI and explicitly by developers
when training. Core dependencies and Stage 7C Windows/OCR package installs exclude this extra;
candidate inference is sklearn-free. User-facing training is deferred. Stage 7C fresh Windows
package CI passed in run `36856182669`; package-install training exclusion is distinct from
dependencies independently introduced by OCR. No active/shadow/live model influence.
Stage 7D disk artifacts and explicit lifecycle selection are accepted and reused by Stage 8A.


## 2026-10-03 — Historical: Cookie Fresh 0.2.3 private collector corrective

**FACT — source accepted, committed and pushed; release/installed acceptance tracked separately.**
This section supersedes earlier candidate versions and mixed collector semantics.
Accepted product-source commit:
`4168d8a0f598a63fbba086d0c2e2d9e4e57309af`
(parent `51fcb501081c3e112cb85fb57d05df73ff9741eb`) on
`fix/live-chrome-pairing-2026-09-15`.
Desktop `0.2.3`, extension `0.2.4`, protocol `2.1`, contract `summary-detail-plan-v2`,
build `cookie-fresh-collector-0.2.4-plan-v2`, parser `olx.kz-2026-10-03.1`.
Manifest public key, stable extension ID, pairing storage/security and loopback origin remain.
The manually dispatched final release gate run `37122216720` completed successfully on the exact
product-source SHA and published the verified prerelease installer. Installed/live 0.2.3 acceptance
remains a separate next-machine step.

Live Phase 0 in the Codex in-app Chromium browser verified OLX private selection through
`search[private_business]=private` plus exact `button[data-is-active]` controls: RU Частные=true,
Бизнес=false, Все объявления=false; KZ Жеке=true, Бизнес=false, Барлық хабарландырулар=false,
also on page 2. Locale corrective uses finite exact aliases after whitespace/case normalization;
one control per semantic is required, duplicates/wrong states/query fail closed, missing controls
wait within the same hydration deadline. Explicit account type is in
`[data-testid="ad-parameters-container"] p`: Частное лицо / Жеке адам -> private,
verified Бизнес in both locales -> business, absent/unrecognized -> unknown metadata.
Only explicit Business causes a source mismatch. Verified KZ /kk/... search and
/d/kk/obyavlenie/... listing inputs normalize to existing RU canonical wire URL identities;
city/query/sorting/page proof, Python/schema and all atomic versions remain unchanged.
Optional source nickname is display metadata, never seller identity. The connected native
Chrome browser was unavailable to tools; these observations do not claim an installed
0.2.3 Windows/Chrome end-to-end acceptance.

Authoritative `MarketplaceCity` separates stable key, canonical Russian display, aliases
and verified OLX route: ekibastuz/Экибастуз/ekibastuz, pavlodar/Павлодар/pavlodar,
aksu/Аксу/aksu_5689, astana/Астана/astana, almaty/Алматы/alma-ata.
Алматы, Алма-Ата, Алмата and case/spacing variants share key almaty. Known district/date
suffixes normalize before city matching. Generic transliteration routing is removed.
Settings save canonical display in owner order, deduplicate aliases, reject unsupported
cities in Russian before navigation. Legacy rotation strings normalize on read and next
normal write; new private market evidence/backfill use the same stable key. History is not
mass rewritten. Live Алматы page 2 retained private, 100000–130000 KZT and newest-first.

Runs start fresh page 1, then bounded historical backfill when fresh reserve is insufficient.
Durable city/filter-scope progress overlaps one page on resume. Unprocessed reserve tails and incomplete historical pages retain the earliest unfinished
page. Explicit bounded skips resolve this run slot; overlap/full-history wrap rechecks them
without permanently pinning discovery to an unavailable page. Failure does not advance durable discovery. Target10–100
means successfully persisted NEW/CHANGED snapshots (existing10 preserved); independent
attempt cap2*target+2, page capmin(12,max(3,ceil(target/10)+2)), navigation timeout and
run budget apply. Default run budget1800 seconds, normal detail delay3 seconds (3–300),
retry backoff5/10 seconds. Global time expiry preserves accepted work as partial success.
Unchanged stale details reopen after7 days, at most2 slots behind fresh/reserve slots,
and count only when a changed snapshot is persisted. Accepted detail price reconciles the
trusted same-run market projection before evaluation. A newer detail price outside configured
bounds is retained but does not consume processed target; reserve can fill the target.
Automatic active-run triggers are
dropped; completion, failure and cancellation restart the automatic interval gate.

Migration0016 is additive: existing summaries default `legacy_unverified`; only new proved
pages enter `private_verified`. Adds optional seller_display_name and collector_discovery.
Legacy snapshots, seller records, price history, notifications and human events remain.
Private evaluations/comparables/current bands/analysis/Hot intents ignore automated seller
commercial heuristics; explicit manual blacklist/whitelist remain authoritative. Private
seller features are neutral in deterministic evaluation and personalization. Explicit
Business revokes current trust and stops pending analysis without deleting history.

Owner decisions: standalone Персонализация and Оценка сделки are hidden, as is the sidebar
notification checkbox; backend interfaces remain. Мои оценки remains directly usable.
Normal Listings has optional Продавец nickname/dash, without seller gate status/reason.
Actual installed0.2.2 diagnosis:28 displayed rows,0 labelable;25 supported rows passed
snapshot/market/source/condition checks but all28 failed latest-global-batch freshness.
Latest batch31 was empty after city scope changed;3 legacy rows also lacked current pointers.
False Доступно counts now derive from actual can_label. Exact displayed immutable evaluation
binding remains; stale writes reject transactionally, refresh the panel and append no wrong
HUMAN event. Relabels append. Successful evaluation persistence signals a queued Qt bridge
for visible refresh/deferred activation, with updating rows explicit.

Telegram Settings shows onboarding, healthy stored-credential test, temporary retry and
terminal reconnect states. Terminal failures stay visible until verified reconnect; secrets
are neither shown nor logged. Frozen Hot-transition intents remain durable and independent
of delivery retry, score/drop sliders and accepted-result counts. Telegram copy exposes frozen asking price, quick-sale range/base, margin range/base and
confidence; Windows keeps the same frozen economics in a compact message.
Dead Settings sliders are hidden. Approved cookie/radar artwork is preserved; deterministic
alpha/resize generation produces clean PNG/ICO/extension icons with transparent corners.
Console flash is deferred/untouched. Owner evidence points to Paddle/PaddleOCR `where nvcc`
and `where ccache` startup subprocesses; no new live verification or console workaround is
included. The future decision card is excluded.

## 2026-10-04 — A1 technical corrective (verified locally; pending installed acceptance)

This section supersedes the preceding ratings freshness and deferred-console statements
for the current working-tree implementation, without changing historical acceptance.
Starting HEAD is `bd436e6a41f6ce0337a2923d019481641393ec8a` on
`fix/live-chrome-pairing-2026-09-15`; desktop/extension/protocol identities remain
`0.2.3` / `0.2.4` / `2.1`, with the accepted collector contract/build/parser unchanged.

The Chrome service worker incorrectly supplied runtime client `0.2.3` to a handshake
requiring `0.2.4`. It now consumes shared `CLIENT_VERSION`; build fails on disagreement
with manifest/package versions. Explicit incompatibility remains terminal, malformed or
transient replies retry, and superseded sockets cannot change current authentication state.
Stored pairing, origin/token checks and stable extension identity remain intact.

Ratings freshness now uses the latest immutable evaluation **for that listing**, rather
than membership in the latest global batch. Other-city and empty/failed batches preserve
an otherwise current binding. Display/read and transactional write still share snapshot,
private source, summary, condition and eligibility checks; exact displayed evaluation ID
is required, stale/mismatched writes fail without appending HUMAN events, and relabels
append after restart. No UI force-enable or migration is introduced. Comparable/settings
changes are represented once a new evaluation for the listing is persisted; rating writes
do not recompute economics or fingerprint the raw comparable pool.

Windows Paddle startup probes `where nvcc` and `where ccache` now receive
`CREATE_NO_WINDOW` only from `paddle.utils.cpp_extension.extension_utils`, during OCR
import/engine initialization in the dedicated child. Other commands/callers and non-Windows
execution pass through unchanged; the temporary `check_output` adapter is restored even
on failure. Availability, exit status and stdout are preserved; native Windows diagnostics
may use a different language without an inherited console. The internal packaged smoke
now recognizes twice through the real worker and closes it on success/failure.

Verification: final focused Python selection passed **93 tests** (ratings/current snapshot,
collector loopback/runtime/panel, Paddle/process/probe/smoke); touched Python Ruff and strict
mypy passed (8 files), UTF-8 check and `git diff --check` passed. Existing final Chrome
result is **104 tests**, typecheck and build passed; no extension changes followed it.
All six pinned OCR model SHA256 values matched official PaddlePaddle files. Local PyInstaller
build, distribution check, packaged extension content parity and real packaged OCR smoke
passed. Native source probes carried flag `0x08000000`; repeated/relaunched real workers
closed. Two additional packaged runs exited 0 with no surviving observed children or visible
process-tree windows in periodic sampling. This is local evidence, not continuous ProcMon
coverage or installed Windows/Chrome/private OLX acceptance.

The diagnostic package records modified working-tree provenance (`verification_only=true`);
it is not a clean-source release artifact. Full Python suite, Actions, installer and release
were not performed during A1 local verification. Installed/live acceptance remains unverified.

## 2026-10-04 — A2 bounded integration hardening (committed and pushed)

A2 commit `76f12fcc71c4bb765f2c8c70f139e5005ffb9ffa` follows A1 commit
`921f83cb8a6dff6a05b4921addbefea2bffe16fe`. A1 and A2 are committed and pushed on
`fix/live-chrome-pairing-2026-09-15`. Product identities remain desktop `0.2.3`, Chrome
`0.2.4`, protocol `2.1`, contract `summary-detail-plan-v2`, build
`cookie-fresh-collector-0.2.4-plan-v2`, parser `olx.kz-2026-10-03.1`.

A2 verified Chrome reconnect/pairing, ratings propagation, collector scheduling/run-state,
counters/backfill/private provenance, notification transitions/delivery, and fresh/upgrade
initialization against focused source and deterministic test evidence. Chrome pairing writes
are serialized in command order, and stored-pairing reads are ignored while a write is pending
or after their generation is superseded. Protocol, origin, extension identity, authentication,
and pairing validation remain unchanged.

Focused verification: 248 selected Python integration tests passed; Chrome lifecycle/policy
selection passed 16 tests and the final Chrome suite passed 107 tests; extension typecheck and
build passed; `git diff --check` passed. The full Python suite was not run. Fresh/upgrade checks
used temporary databases; no owner database was used. No live OLX collection, Telegram send,
installed Windows/Chrome acceptance, installer, Actions, or release was performed. Installed/live
A1/A2 acceptance remains **NOT verified**.

## 2026-10-04 — A2.1 SOL audit corrective (CTO accepted; installed/live acceptance pending)

A2.1 is the active corrective based on local A2 HEAD
`76f12fcc71c4bb765f2c8c70f139e5005ffb9ffa`; this task does not verify remote publication.
Its scope is
collector-summary currentness across ratings, opportunities and Hot delivery; pairing storage
failure recovery; a cross-layer identity consistency regression test; and this context update.
Product identities remain desktop `0.2.3`, Chrome `0.2.4`, protocol `2.1`, contract
`summary-detail-plan-v2`, build `cookie-fresh-collector-0.2.4-plan-v2`, parser
`olx.kz-2026-10-03.1`.

A2.1 was CTO-reviewed against A2 HEAD 76f12fcc71c4bb765f2c8c70f139e5005ffb9ffa and
accepted after the final local verification gate. Installed/live acceptance remains unverified.
A2.1 now shares one semantic currentness predicate across ratings, opportunities and
Hot notification eligibility, so a collector run ID change alone does not stale unchanged
source evidence; changed source/evaluation evidence does. Pairing storage rejection now
reconnects from the last durable token when the failed write is still the latest command, while
generation checks protect newer pairings. Added end-to-end failed-run/cancellation currentness,
cross-layer identity consistency, and deterministic pairing-write failure regressions.
Hot-transition notification identity remains anchored to the first Hot evaluation in a contiguous
transition, while unsent channel payloads follow the latest semantically current Hot evaluation.
Collector `market_run_id` stays in persisted evaluation provenance but is excluded from semantic
input fingerprints.

The final A2.1 corrective also freezes `market_dependency_sha256` from the exact same-city
`MarketComparable` pool used by `QuickSaleMarketEstimator`. All estimator inputs are covered:
pool membership/private scope, price/currency, hardware, evidence quality, effective owner
eligibility, observation time and coverage/search bounds. Ratings, Opportunities and both Hot
channel readers compare that dependency alongside the target's own semantic evidence. Changed
comparable evidence persisted before collector failure/cancellation now fails safe until an
evaluation covers the new pool. Older evidence without the market binding also fails safe;
successful reevaluation appends new history without modifying old evaluations.

Run ID alone remains audit-only. A later observation timestamp is a distinct economic input
because the estimator uses relative recency weights and maximum observation age. Changing only
evaluation wall-clock time does not change persisted source identity; existing estimator refresh
semantics still account for time-induced output changes. Read SQL never runs the estimator: a
materialized city fingerprint projection computes each pool digest once per statement, without
cross-transaction caching. Successful Hot -> Hot recovery updates pending payload economics while
preserving the original transition key.

Verification: final full Python suite passed (1125 tests); Ruff passed; strict mypy passed for 246
source files; Chrome build and TypeScript typecheck passed; the full Chrome suite passed (110/110);
`git diff --check` passed. The new pending Hot -> Hot regression reproduced red before correction
in both channel readers, and the run-ID-only fingerprint regression reproduced red before correction.
Installed/live A1/A2 acceptance remains **NOT verified**. No commit, push, Actions, release, installer,
live OLX or live Telegram work is part of this corrective.

## 2026-10-05 — Phase B unified UI and source identity pass (ACCEPTED)

Phase B starts from `29f5a3952e1945fe52b538562cdc77510b1ad1be` on
`fix/live-chrome-pairing-2026-09-15`. Owner-facing desktop navigation keeps `Мои оценки`
visible and leaves standalone Personalization and Deal Calculator hidden. Overview now has four
compact operating metrics with direct links to Listings, ratings and Settings. The selected Listings
decision card reads only the exact current, semantically bound private evaluation using A2.1
currentness; absent/stale evidence shows `Оценка обновляется…`. No evaluation or economics is
recomputed for presentation. Listings show title, price, city, current system band, concise hardware,
and optional seller display name; missing display names are `—`.

`Мои оценки` uses a narrower seven-column table, Russian verdict labels and neutral `Обновляется…`
for stale evaluations; labelability and exact evaluation-ID write rules remain unchanged. Collector
presentation names successful new/changed processing, detail attempts and result pages separately;
internal offline-acceptance controls were removed from the owner page. Telegram connected, retry and
reconnect states explain the Hot transition contract. Chrome popup no longer exposes the extension
ID, including in its status response. The accepted cookie/radar assets and their desktop, window,
Chrome and packaging references were verified without asset changes.

Phase B source identities are desktop `0.2.4`, Chrome extension/client `0.2.5`, protocol `2.1`,
contract `summary-detail-plan-v2`, build `cookie-fresh-collector-0.2.5-plan-v2`, and parser
`olx.kz-2026-10-03.1`. The existing manifest public key and extension ID are unchanged.

CTO source and visual review passed. All five deterministic screenshots (Overview, Listings with
decision card, `Мои оценки`, `Сбор OLX`, and Settings / Telegram connected) were accepted with no
visual release blocker.

Owner-facing Listings verdicts and system-band filters use the same shared A2.1 semantic-currentness
predicate as the selected decision card. Staleness removes the old verdict from both the row and
filters; unrelated empty/partial batches and run-ID-only changes do not stale a semantically current
evaluation. Manual seller controls and verified-private scope remain enforced. Phase B is accepted;
CTO source and visual review passed.

Verification: final full Python suite passed (1131 tests); the focused currentness/filter/UI set passed
(58 tests); UTF-8 check, Ruff over `src` and `tests`, strict mypy (246 source files), Chrome
typecheck/build, Chrome suite (110/110), `git diff --check`, and focused icon/extension identity
checks passed. Five deterministic review screenshots are in `B-ui-review/`, captured from a
disposable fixture database. CTO source and visual review passed.
Phase B source commit is `53da9b2ac7a36dec8d32dd70056c2ba9256057a7`. Phase C release and
installed/live acceptance are closed below.

## 2026-10-05 — Phase C final release and installed/live closeout

**FINAL STATUS: Phase A1 `CLOSED`; Phase A2 `CLOSED`; Phase A2.1 `CLOSED`; Phase B `CLOSED / ACCEPTED`; Phase C `CLOSED`. Cookie Fresh 0.2.4 is `LIVE VERIFIED / RELEASED`.**

Product/release identity is desktop `0.2.4`, Chrome extension/client `0.2.5`, protocol `2.1`,
contract `summary-detail-plan-v2`, collector build `cookie-fresh-collector-0.2.5-plan-v2`, parser
`olx.kz-2026-10-03.1`.

Accepted product source is commit `53da9b2ac7a36dec8d32dd70056c2ba9256057a7`
(`feat: finalize Cookie Fresh 0.2.4 product pass`) on
`fix/live-chrome-pairing-2026-09-15`.

Final release gate:
- workflow: `Build Windows Installer to Release`;
- run ID: `37278604994`; event: `workflow_dispatch`;
- exact head SHA: `53da9b2ac7a36dec8d32dd70056c2ba9256057a7`; conclusion: `success`;
- `quality / Windows / Python 3.12`: `success`;
- `chrome-extension / Chrome extension / Node 22`: `success`;
- `Build verified Windows installer`: `success`;
- release tag: `windows-test-53da9b2ac7a36dec8d32dd70056c2ba9256057a7`;
- installer: `cookie-fresh-setup-0.2.4-windows-x64.exe`;
- installer SHA-256: `f0d01e78baa19b7679dfb5208e4f8842a48f3511947d87719393a0f17a90dd72`.

Owner installed/live acceptance:
- Cookie Fresh 0.2.4 upgraded over the prior installation; existing local data and listings survived.
- Chrome extension 0.2.5 loaded and worked; pairing succeeded. After full application exit and restart,
  data remained present and Chrome reconnected correctly.
- One real OLX collection completed with 10 listings processed; background collection did not take
  browser/window focus, and no CMD/OCR console flashes were observed.
- New/current listings accepted human ratings; old or unproven stale ratings remained non-labelable
  and showed `Обновляется…` as required by currentness rules.
- Telegram test message was delivered successfully. The owner reviewed the installed UI and reported
  it working normally.

This closeout supersedes the dated 0.2.3 release and the then-pending A1/A2/A2.1 installed-acceptance
notes above; those entries remain historical evidence. No further Phase C work is pending.
