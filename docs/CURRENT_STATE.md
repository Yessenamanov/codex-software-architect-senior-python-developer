# Cookie Fresh current state — 2026-10-03

This file is the authoritative continuation snapshot. Historical handoff/status files remain useful
as chronology, but this document supersedes their old branch, release-candidate, live-collector,
and rating-plan status.

## Current source candidate

Canonical owner decisions and accepted-stage evidence are in `PROJECT_CONTEXT.md`.
Branch: `fix/live-chrome-pairing-2026-09-15`.
Cookie Fresh rebrand starting SHA: `34d46ba4c20916d1d12c25641c6f4b1f2d8a8112`;
the preceding collector corrective is CTO accepted, committed and pushed.

Current target identities:
- Desktop **Cookie Fresh 0.2.2**, executable `Cookie Fresh.exe`.
- **Cookie Fresh Collector 0.2.3**, build `cookie-fresh-collector-0.2.3-plan-v1`.
- Protocol **2.0**, contract `summary-detail-plan-v1`; pairing/key/extension ID unchanged.
- Installer AppId `{5E32976D-A559-4B32-89EF-D5235C6B36D7}` unchanged.
- Fresh data uses `%LOCALAPPDATA%\Cookie Fresh`; existing `%LOCALAPPDATA%\AI Laptop Hunter`
  data is reused in place without a rebrand migration, overwrite or deletion.
- `ai_laptop_hunter` remains the internal Python namespace and DB compatibility filename.

The current outcome is the approved-logo rebrand and Russian user-facing presentation pass.
Versions identify the source candidate; they do not prove packaged, installed or live acceptance.
No commit/push, GitHub Actions, release workflow, installer publication or live OLX run is
allowed in this task. A later combined Windows release gate remains separate.

Stage 5 visible Windows+Chrome Protocol 2.0 acceptance and Stages 6–9 are accepted/closed.
Preserve the accepted inactive-tab/hydration corrective, one controlled tab, one search page,
10-card limit, delay/concurrency, city rotation and deterministic/personalization boundaries.
The current local installed build and loaded Chrome worker are unknown without fresh evidence.
Do not infer private local configuration from repository defaults.

## Historical live collector evidence

The Windows desktop + authenticated loopback + unpacked Chrome extension path works in a real
visible Chrome session.

A live failure on 2026-09-19 was diagnosed exactly:

- the desktop expected the newer generic target semantics;
- Chrome was still executing an older cached unpacked-extension service worker;
- the stale extension sent a search-phase progress total based on search count;
- the desktop correctly rejected that incompatible semantic message and cancelled the run;
- reloading **AI Laptop Hunter Collector** (the name at that time) on `chrome://extensions` loaded the current packaged
  extension and the live run succeeded.

This was not a pairing/WebSocket disconnect. It exposed a version-discipline defect: protocol
semantics had changed while both generations still identified themselves as protocol `1.0` /
client version `0.1.0`. Protocol `2.0` now rejects stale extension versions, capabilities,
contract versions, and build identities during handshake, before a run begins.

## Current runtime behavior

Implemented now:

- Chrome Manifest V3 collection with pairing/reconnect, bounded navigation, cancellation and
  circuit breakers;
- collector protocol `2.0`: one search summary page, summary evidence persistence, a deterministic
  desktop ordered detail plan, then only planned detail navigation; desktop enforces the next
  plan ID with an explicit position advanced only after successful ingestion;
- unavailable planned details stop collection at the accepted plan prefix with truthful counters;
  `request_budget_exhausted` is reserved for actual aggregate navigation-attempt exhaustion,
  while unavailable/removed details below that budget complete as `results_exhausted`;
- transactional SQLite listing/snapshot/price history;
- durable background photo/OCR analysis queue;
- evidence-first CPU/GPU/RAM/SSD extraction with catalog normalization and source conflicts;
- validated runtime hardware catalog and deal-policy assets;
- one current, minimal market-summary record per received listing, independent of detail ingestion;
- same-city A/B/C/D comparables and policy-weighted quick-sale ranges with effective sample,
  confidence, and bounded-coverage metadata, available as an application use case;
- a pure deterministic Stage 3 deal evaluator with baseline/repair/charger reserves, all-in cost,
  margin low/base/high, family-prior liquidity, evidence/market/condition confidence, seller
  eligibility gating, hard rejects, batch scarcity, and explainable Hot/Potential/Ordinary/Bad
  bands;
- explicit unknown gaming/non-gaming state: class-dependent battery/charger economics remain
  unknown rather than being guessed, and hard-reject candidates cannot count as stronger
  alternatives;
- append-only `deal_evaluation_batches` and `deal_evaluations`, with deterministic batch input
  SHA-256 and exact policy/catalog byte SHA-256;
- startup and successful-collector-run evaluation refresh on a separate SQLite-owning thread;
  active detail listings in enabled cities use current summary asking price/hardware, and same-city
  comparables are loaded once per city;
- Hot/Potential screens read the latest persisted band with explicit liquidity/margin/confidence
  ordering and purchase, reserve, margin, and unknown-evidence explanations;
- current-snapshot structured condition assertions with polarity, source, rule ID, conflict state,
  and versioned parser/analyzer output; local negation is rule-aware, and no-boot/no-display are
  distinct assertions mapped to the existing Stage 3 hard-reject code;
- persisted seller-risk provenance from Seller Intelligence with the existing confidence threshold;
- migration 0012 linking `deal_hot` notifications to exact deal evaluations, with recoverable,
  idempotent Hot-transition reconciliation and superseding of stale pending alerts;
- exact-model curated knowledge base for three preserved model families;
- seller eligibility gating;
- Windows/Telegram notification infrastructure;
- Hot/Potential views, rating-feedback storage, deals/history, backup/restore, diagnostics,
  retention workflow, packaging, and installer lifecycle tests.

Accepted later stages (see canonical context for exact SHAs/evidence):

- Stage 6 deterministic pre-ranking, 8+2 exploit/explore selection and one-city rotation;
- Stages 7–9 immutable label-bound datasets, manual offline training/artifact lifecycle,
  shadow observation and explicit opt-in within-band personalized ordering.
Automatic retraining and automatic activation remain excluded.

Stage 3 remains a pure domain engine. Stage 4A/4B write separate evaluation history and never
map bands into `advertisements.rating` or `advertisements.analysis_confidence`. Stage 4B uses
condition evidence only from the current latest detail snapshot; a pending analysis leaves
condition confidence low rather than reusing an older snapshot. Direct, non-conflicted seller text
is required for automatic hard rejects; OCR-only defects cannot trigger them. Unknown seller
identity remains unknown risk. Hot notifications follow persisted band transitions, not numeric
ratings; historical notification rows remain readable. Human labels remain separate future
calibration evidence.

## Approved product direction for deal intelligence

Canonical design inputs:

- `docs/COOKIE_FRESH_KNOWLEDGE_V1_DRAFT.md`
- `docs/COOKIE_FRESH_KNOWLEDGE_V1_EXPANDED_DRAFT.md`
- `docs/DEAL_RANKING_ALGORITHM_V1_DRAFT.md`
- `resources/deal_policy.v1.json`
- `resources/hardware_catalog.v1.json`

Owner strategy currently encoded by those drafts:

- soft purchase target: 40k–180k KZT;
- Ekibastuz is the default market;
- Pavlodar+Aksu, Astana, and Almaty are optional only when the user enables them;
- <=7 days resale is excellent, 8–21 days acceptable;
- baseline preparation reserve is 10k KZT;
- 15k+ expected net margin is clearly attractive;
- 8–10k remains valid profit and can be Potential when liquidity is fast and stronger options
  are scarce;
- old hardware is not rejected merely for age;
- Dell/Lenovo/Asus/HP/Acer receive a soft preference;
- HYDRA is an explicit no-name reject seed;
- cracked display, liquid damage, no-boot/no-display, severe board/power fault, and parts-only
  state are hard-reject conditions when positively evidenced.

## Logic-audit constraints

The 2026-09-28 audit found and closed the following design traps in the documentation/drafts:

1. **No disappearance-as-sale inference in v1.** Newest-first, bounded search coverage cannot prove
   that a missing listing sold. Last-seen/disappearance may be stored, but it is not a current
   quick-sale or liquidity signal until a future explicit revalidation/coverage contract exists.
2. **No automatic cross-city pooling.** A candidate is priced against its own city. Optional
   cities are separate markets unless the user later enables an explicit cross-city rule.
3. **Historical seed deals are not automatically live comparables.** They remain calibration
   evidence until sale time, city, and sufficient comparable hardware metadata are known.
4. **Summary-only hardware evidence is weaker than detail-confirmed evidence.** It receives a
   lower comparator evidence weight and cannot create a precise estimate from ambiguous text.
5. **Hardware aliases require boundary/context-safe matching.** Bare numeric GPU aliases and raw
   substring matching are forbidden; longest/specific matches win.
6. **Defect phrases require positive/context-aware evidence.** A phrase such as “не залит” must
   not trigger a liquid-damage hard reject.
7. **One-search-page provisional envelope remains binding.** Multiple configured cities must not
   multiply search-page navigations per run; the accepted implementation rotates one selected
   city/search per run.
8. **Breaking transport semantics require a protocol bump.** No future semantic change may remain
   under `1.0` merely because the JSON shape still parses.
9. **Stages 1–4B are implemented but remain separated by responsibility.** Stage 1 owns validated
   runtime hardware/policy assets and normalization, Stage 2 owns summary-market evidence and
   same-city quick-sale estimation, and Stage 3 owns pure deterministic deal economics/bands.
   Stage 4A owns versioned evaluation persistence and Hot/Potential UI wiring. Stage 4B owns
   structured condition/seller evidence and recoverable Hot-transition notifications.

See `docs/LOGIC_AUDIT_2026-09-28.md` for the full audit record.

## External-policy state

The OLX response/reference product gate was removed by the owner's 2026-10-02 decision.
Fresh installations enable the collector after the packaged Chrome extension is loaded and paired.
Legacy `[olx_approval]` settings are accepted but ignored. The existing one-search-page,
10-detail-card and 10-second minimum-delay defaults remain unchanged.

Any summary-ranking implementation must improve which detail pages are selected **inside** the
authorized/configured navigation budget; it must not use ranking as a reason to increase traffic.

## Current presentation decisions

- Approved compact cookie/radar/laptop mark derived from the owner's PNG; no alternate logo.
- Russian labels: Выгодное / Перспективное / Обычное / Невыгодное; enum storage unchanged.
- **Мои оценки** replaces the training-page title; user actions replace internal ML terminology.
- Stored UTC/ISO dates display in the machine's local timezone as `DD.MM.YYYY HH:MM`.
- The misleading safe-mode Overview card is removed.
- The already removed OLX approval/reference/date gate stays removed.

Local source/rendered verification is required for the candidate. Historical CI/live runs above
are evidence for their original builds only. Do not rebuild/release merely because docs changed.
