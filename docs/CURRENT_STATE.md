# Current state — 2026-09-30

This file is the authoritative continuation snapshot. Historical handoff/status files remain useful
as chronology, but this document supersedes their old branch, release-candidate, live-collector,
and rating-plan status.

## Repository and installed build

Current working branch:

`fix/live-chrome-pairing-2026-09-15`

The currently installed Windows test build that passed the live Chrome collection is based on:

`b1bfc319febd1d4db89131245f16afe1b9010fc1`

The deal-intelligence design package began as documentation/draft resources at
`c4faa4f667be5fc554c57b4c543348655edb7e45`. Stages 1–4B are now implemented. The accepted
Stage 3 corrective commit is:

`47538936e27a0d4862bb9f1619aa10cfb885d929`

Its GitHub Actions run `36421163991` completed successfully on 2026-09-28: Windows/Python,
Chrome extension, and Windows packaging all passed. Stage 4B implementation is based on
`39c655cd7852ce7374ea48cc183fb108397a43ea` with a corrective condition-parser pass.
Stage 4 is complete. Stage 5 Protocol 2.0 source implementation is complete after corrective;
visible Windows+Chrome Protocol 2.0 acceptance is still pending. Stage 6 starts only after
Stage 5 acceptance. The corrective is based on `908a07d2b359f1293ac025362292a552bc73d215`.
Desktop requires client `0.2.1`, contract `summary-detail-plan-v1`, and build
`hunter-collector-0.2.1-plan-v1`; stale Stage 5 `0.2.0` is rejected before connected state.
Pairing tokens and the manifest key/extension ID remain reusable.

Do not infer the user's current local configuration from repository defaults. Source defaults
remain conservative/disabled where documented; a user's installed configuration is private local
state and may differ.

## Live collector status

The Windows desktop + authenticated loopback + unpacked Chrome extension path works in a real
visible Chrome session.

A live failure on 2026-09-19 was diagnosed exactly:

- the desktop expected the newer generic target semantics;
- Chrome was still executing an older cached unpacked-extension service worker;
- the stale extension sent a search-phase progress total based on search count;
- the desktop correctly rejected that incompatible semantic message and cancelled the run;
- reloading **AI Laptop Hunter Collector** on `chrome://extensions` loaded the current packaged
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

Not implemented yet:

- Hunter pre-ranking and 8+2 exploit/explore selection before detail navigation;
- automatic/personalized retraining from human labels.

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

- `docs/HUNTER_KNOWLEDGE_V1_DRAFT.md`
- `docs/HUNTER_KNOWLEDGE_V1_EXPANDED_DRAFT.md`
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
   multiply search-page navigations per run before written authorization allows that. Until then,
   a multi-city implementation must rotate one selected city/search per run.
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

## Next implementation order

The deal-intelligence roadmap has seven major stages. Stages 1–4B are implemented locally;
Stage 4B is complete.

1. **Done — Stage 1:** strict loaders for deal policy and hardware catalog, wheel/PyInstaller
   assets, packaged-asset validation, safe hardware normalization, and GPU extraction.
2. **Done — Stage 2:** lightweight summary-market persistence, same-city comparator selection,
   weighted robust quick-sale ranges, confidence, and limited-coverage reporting.
3. **Done — Stage 3:** pure deterministic cost reserves, all-in economics, confidence,
   hard-reject handling, batch scarcity, and explainable Hot/Potential/Ordinary/Bad bands.
4. **Stage 4 implemented:** 4A versioned evaluation persistence + real Hot/Potential UI; 4B
   current-snapshot condition/seller evidence and recoverable Hot notifications.
5. **Source complete after corrective — Stage 5:** collector protocol `2.0`: summary phase ->
   desktop ordered detail plan -> detail phase, with explicit handshake capability/build identity and stale-client
   rejection. Local gates verify code; visible Windows+Chrome v2 acceptance is pending.
6. **Next, only after Stage 5 acceptance — Stage 6:** deterministic Hunter pre-ranking and
   8+2 exploitation/exploration
   inside the approved navigation envelope. Stage 5 selects the first configured city/search;
   Stage 6 owns rotation across enabled cities without adding search pages per run.
7. **Stage 7:** only after bootstrap behavior is validated, add export/holdout-based personalized
   calibration from human labels; never train on system-generated labels.

Do not rebuild/release merely because documentation changed. A runtime implementation stage needs
its own tests and a deliberate Windows build/live acceptance cycle.
