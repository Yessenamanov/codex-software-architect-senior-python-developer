# Delivery plan

## Current execution order — 2026-10-03

WIP = 1: Cookie Fresh rebrand + complete Russian presentation/localization corrective.
Start from the accepted collector corrective `34d46ba4c20916d1d12c25641c6f4b1f2d8a8112`.
Desktop candidate 0.2.2; extension 0.2.3. Preserve upgrade state, AppId, pairing/key/ID,
collector traffic/hydration and all deterministic/personalization semantics.
Run local focused checks and rendered UI review; export the patch for CTO review.
No commit/push, Actions, release workflow, installer publication or live OLX in this task.

Stages 1–9 are accepted/closed; Stage 10 final installed acceptance is separate.
`PROJECT_CONTEXT.md` owns current decisions. The checklist below retains earlier delivery
history and proposed/deferred work; it must not reopen accepted stages or supersede that context.
The former OLX approval/reference gate is removed and is not an outstanding prerequisite.

## Historical foundation decisions

- [x] Confirm target marketplace: OLX Kazakhstan (`olx.kz`).
- [x] Verify official API scope: it cannot read other sellers' listings; unsuitable for market monitoring.
- [x] Select a dedicated Google Chrome Manifest V3 extension as the autonomous browser-collection architecture.
- [x] Request written OLX approval for a rate-limited public-listing monitoring integration or access to a partner API. The published email bounced; the official OLX Kazakhstan Help Center accepted the request on 2026-09-08.
- [x] Historical approval-record workflow implemented, then removed by the owner on 2026-10-02.
  No reference/date/response prerequisite remains in current collection UI.
- [x] Collect anonymized current search/detail listing fixtures and version their contract tests.
- [ ] Extend the fixture set with approved removal/change cases when those states are observed.
- [ ] Obtain OLX confirmation for the proposed source-evidence retention/deletion policy.
- [x] Define the data-minimizing proposed retention/deletion policy for OLX review.
- [x] Implement and test the configurable, audited source-evidence redaction job behind a
  local retention enable setting.
- [x] Confirm KZT-only pricing, user-filterable Kazakhstan geography, and UTC/local-display time policy.
- [x] Define the acceptance dataset and target precision/recall for hot/potential notifications.
- [x] Confirm Windows Credential Manager Telegram recovery UX and PySide6 tray notifications.

## Foundation completion

- [x] Preserve the complete source specification and document tested recovery on a clean Windows computer.
- [x] Add a dependency bootstrap that does not assume the Python launcher already exists.
- [x] Add baseline SQLite migration and transactional schema initialization.
- [x] Add and fault-test the repository transaction boundary for listing ingestion.
- [x] Add rotating log redaction and operational health checks in the desktop UI.
- [x] Add verified manual SQLite backups with bounded retention.
- [x] Keep backups explicitly manual, show their path, and write new-computer restore instructions.
- [x] Add user-confirmed restore workflow with integrity/schema verification and a safety backup.
- [x] Add Windows CI: UTF-8 validation, compilation, Ruff, mypy, pytest/migrations, UI smoke, and wheel build.
- [x] Package immutable runtime assets and use verified `%LOCALAPPDATA%` storage with non-destructive legacy import.
- [x] Add reproducible verified PyInstaller `onedir` development artifacts in Windows CI.
- [x] Bundle PaddleOCR and pinned trained detection/recognition models in the Windows installer.

## OLX browser adapter

- [x] Verify the public OLX.kz category and listing-page field contract.
- [x] Add configuration-driven, manual browser extraction for listing summaries and detail pages.
- [x] Complete Chrome collector Stage A: Manifest V3 skeleton, strict protocol, pairing store, and authenticated loopback transport.
- [x] Pin the unpacked extension ID and add one-click Chrome/folder setup actions in the desktop UI.
- [x] Implement Stage B passive fixture-backed search/detail extraction and regression tests.
- [x] Validate the Stage B content script in a dedicated windowed Chrome profile.
- [x] Implement Stage C controlled navigation, ingestion, deduplication, and failure handling.
- [x] Accept Stage C with repeated visible bounded runs in a dedicated Chrome profile.
- [x] Implement Stage D autonomous scheduling, reconnect recovery, and collection health UI.
- [x] Add a cancellable in-application offline acceptance run covering 100 unchanged cycles,
  deduplication, a real price-history transition, and isolated database integrity.
- [ ] Accept Stage D after the verified restart recovery with a longer approved bounded soak.
- [x] Capture, sanitize, review, and commit current search/detail fixtures before enabling collection.
- [x] Add circuit breakers for CAPTCHA, access denial, login walls, and broad selector drift.
- [x] Add an aggregate navigation-attempt limiter that counts timeout retries against the
  provisional per-run page budget.
- [x] Preserve the bounded navigation budget; removal of the approval gate does not expand traffic.
- [x] Move per-run navigation limits into validated configuration with conservative disabled defaults.
- [ ] Add approved, anonymized contract fixtures for page-change regression tests.

## MVP

- [ ] Implement verified OLX adapter with cancellation, retries, rate limiting, and fixtures.
- [x] Implement transactional listing ingestion, deduplication, and price history.
- [x] Normalize verified OLX KZT prices and validate source identity before ingestion.
- [x] Implement OCR adapter with per-photo and per-line evidence provenance.
- [x] Implement bounded OLX-CDN photo download with signature checks and guaranteed temporary cleanup.
- [x] Remove abandoned downloader photo batches safely after an interrupted process.
- [x] Compose bounded photo download, local OCR, Analyzer, cleanup, and versioned persistence.
- [x] Run the analysis pipeline from a durable background post-ingestion worker.
- [x] Persist versioned structured analysis results without inventing uncalibrated confidence or rating.
- [x] Implement deterministic evidence-first extraction of explicit CPU/RAM/SSD values.
- [x] Implement median/IQR market-price estimation with explicit insufficient-data handling.
- [x] Implement transparent score aggregation without embedded policy coefficients.
- [x] Add strict loaders/validators for `deal_policy.v1` and `hardware_catalog.v1`; promote the
  runtime JSON names and include them in wheel/PyInstaller/installer asset checks.
- [x] Implement longest/specific, token-boundary CPU/GPU normalization and GPU extraction; reject
  bare numeric GPU aliases. Defect signals remain data, without an automatic hard-reject parser.
- [x] Add retention-aware summary-market observations with weaker summary-only hardware evidence
  than detail/OCR-confirmed synthetic evidence.
- [x] Implement same-city A→D comparator selection, IQR filtering, weighted quantiles/effective
  sample size, quick-sale ranges, confidence, and bounded-coverage metadata.
- [x] Add deterministic costs, all-in economics, confidence, scarcity, and explainable
  Hot/Potential/Ordinary/Bad deal bands. Stage 3 accepted at
  `47538936e27a0d4862bb9f1619aa10cfb885d929`; all Windows/Python, Chrome, and packaging CI passed.
- [x] Stage 4A: persist versioned batch deal evaluations with policy/catalog content identity and
  switch Hot/Potential UI from legacy numeric rating bands to the latest persisted deal band.
- [x] Implement Stage 4B current-snapshot structured condition and persisted seller-risk
  evidence, plus reconcilable Hot-transition notifications without raw-text defect guessing.
  Stage 4 is complete.
- [ ] Keep current historical seed deals out of live price samples until each record has sufficient
  city, actual sale-time, and comparable hardware metadata.
- [ ] Keep disappearance-based sale/liquidity inference disabled until an explicit coverage or
  direct-revalidation contract can prove absence.
- [x] Implement collector protocol 2.0: summary phase, ordered desktop detail plan, detail phase,
  explicit capability/build handshake, and stale-extension rejection.
- [x] Stage 6 accepted: for target 10, validate 8 exploitation + 2 exploration slots without increasing the
  approved/configured navigation budget or simply opening the first ten cards.
- [x] Stage 6 accepted: under the provisional one-search-page envelope, rotate one enabled city/search per run;
  multiple configured cities must not multiply search-page navigations.
- [x] Stages 7–9 accepted: calibrate/personalize from human labels using an untouched
  identity/time holdout; never train on system-generated labels.
- [x] Implement local PaddleOCR adapter with validated source-line provenance.
- [x] Install and validate local PaddleOCR models on the target Windows hardware.
- [x] Implement versioned, validated, read-only knowledge-base loader.
- [x] Curate and cite initial laptop records in the knowledge base.
- [x] Add historical seed deals, all-in-cost economics, and negotiation-history schema.
- [x] Import user seed deals into the local database through a validated, idempotent, explicit workflow.
- [x] Add manual desktop entry and local history view for deals, costs, and negotiation facts.
- [x] Show fact-based discount, all-in cost, realized profit, and ROI without filling unknown values.
- [x] Support outcome updates and append-only additional costs with an auditable event journal.
- [x] Add a manual asking-vs-negotiated deal-economics calculator with explicit unknowns.
- [ ] Calibrate Negotiation Potential only after accumulating a representative history of real negotiations.
- [x] Combine listing text, local OCR evidence, and curated knowledge in one analysis service.
- [x] Implement durable notification idempotency and delivery-state tracking.
- [x] Implement eligibility-safe durable Windows tray notification delivery.
- [x] Implement the tested Telegram credential-vault, current Bot API, private-chat discovery,
  bounded background delivery, and retry-classification foundation.
- [x] Connect the Telegram setup wizard and delivery runtime to the desktop application.
- [x] Validate Telegram setup and test delivery with the user's bot on the target Windows computer.
- [x] Implement configurable single-instance and graceful system-tray lifecycle.
- [x] Add a bounded cancellable Qt worker with progress and move diagnostics off the UI thread.
- [x] Couple live collection Pause/Resume/Cancel/Exit to the durable OCR worker and bound
  PaddleOCR CPU parallelism after the first real Windows run.
- [x] Apply configured cities before detail-page, photo, OCR, and analysis work.
- [ ] Complete the documented Windows live stability acceptance for responsive navigation,
  Pause/Resume, Cancel, tray Exit, and post-exit process/resource cleanup.
- [x] Complete responsive PySide6 UI polish and connect approved collection progress states.
- [x] Add a first-run checklist with direct Chrome, extension, Telegram, backup, and pairing actions.
- [x] Add an append-only rating-labelling workflow with reasons and calibration progress.
- [ ] Add a one-button sanitized JSON/CSV training-package export with README, SHA-256,
  verification result, exact path, and labelled-count status.
- [ ] Add a leakage-safe offline calibration/evaluation pipeline and a validated versioned
  policy import with preview, explicit activation, and rollback.
- [ ] Add opt-in autonomous local recalibration only after minimum coverage, untouched-holdout
  acceptance, shadow operation, audit history, and automatic rollback are implemented.
- [x] Add validated local search settings for interval, notification score, price-drop threshold, and cities.

## Scheduling

- [x] Implement a serialized, low-overhead scheduler with manual-run requests and error isolation.
- [x] Connect the scheduler to the disabled-by-default collector runtime and UI state.
- [ ] Complete the separately authorized final installed/live acceptance; no OLX response-record gate.

## Seller Intelligence

- [x] Add stable seller identity model, manual blacklist/whitelist, explainable commercial scoring, and early processing gate.
- [x] Persist seller observations, classifications, and listing eligibility without deleting historical data.
- [ ] Extend the approved source contract with real seller ID/profile data before enabling seller matching in OLX collection.
- [x] Add the first PySide6 Sellers screen with filters, explainability, blacklist/whitelist, and profile opening.
- [x] Add the desktop application shell and operational overview counters.
- [x] Add the current-listings screen with separate eligible and filtered evidence views.
- [x] Add dedicated hot/potential opportunity screens and an immutable price-history view.
- [ ] Add seller import/edit workflow and a listing-card seller action when seller identity is available from an approved source.
- [ ] Calibrate commercial thresholds against user-labelled sellers; do not infer them from unlabelled OLX data.

## Hardening

- [x] Add a non-admin, per-user Inno Setup installer contract that preserves all application data.
- [x] Compile and smoke-test installation, packaged startup, legacy-data migration, uninstall, and data retention.
- [x] Package the rebuilt Chrome extension and desktop companion in one verified Windows artifact.
- [x] Document installation, pairing, repair, emergency disable, retention, and uninstall.
- [x] Add upgrade compatibility tests for protocol and parser-contract versions.
- [x] Keep the personal-use executable and installer unsigned by product decision; require a
  trusted certificate only before a future public release.
- [x] Complete live Telegram setup and test-message delivery acceptance with the user's bot.
- [x] Load-test 100,000 listings and recovery from process interruption.
- [x] Fix the dark `QScrollArea` content background on the light-theme **Сбор OLX** screen and
  cover the themed collector container in the UI smoke test.
- [ ] Run acceptance tests on real approved fixtures and tune only against labelled outcomes.
