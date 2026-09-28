# Changelog

## Unreleased

- Documented the owner-approved zero-label deal-intelligence direction: 98 CPU normalization
  entries, 74 GPU entries, 39 laptop-family priors, explainable quick-sale/margin policy, and a
  summary-first 80/20 exploitation/exploration collector design. These resources remain drafts
  and are not active runtime behavior.
- Completed a cross-document logic audit: disabled disappearance-as-sale/liquidity inference,
  required same-city market comparables, kept incomplete historical seed deals out of live market
  samples, required lower evidence weight for summary-only hardware, prohibited bare numeric GPU
  aliases/raw defect substring hard rejects, and constrained multi-city collection to the
  submitted one-search-page envelope until approval changes.
- Recorded the live mixed-version Chrome incident: a stale cached unpacked-extension service
  worker could pair under protocol 1.0 despite incompatible progress semantics. Reloading the
  extension fixed the live run; protocol 2.0 must reject stale capabilities/builds at handshake.


- Fixed the first live-run stability blockers: Pause/Cancel/Exit now control the durable
  photo-analysis worker, cooperative cancellation releases interrupted jobs safely, and
  PaddleOCR uses a bounded two-thread CPU budget so the Windows UI remains responsive.
- Enforced configured cities before requesting detail pages, preventing out-of-area listings
  from entering image download, OCR, analysis, scoring, or notification work.
- Push the laptop category, each selected city, optional price bounds, and newest-first order
  into public OLX search URLs; retain defensive city and price checks before detail pages.
- Fixed the light-theme background of the OLX collection scroll area without changing layout.
- Added an approval-gated **Включить автоматизацию** control that records the OLX response
  reference and approved navigation/retention limits, atomically enables the collector,
  analysis and retention configuration, and supports immediate pause plus persistent disable.
- Added a cancellable **Проверить автоматику без OLX** action that exercises 102 isolated
  protocol/ingestion cycles, deduplication, price history, and SQLite integrity without
  network access or changes to the user's database.
- Added a first-run checklist with direct Chrome, extension, Telegram, backup, and pairing
  actions backed by actual local readiness checks.
- Added append-only four-class listing feedback with structured reasons and visible progress
  toward the 300-example rating-calibration gate.
- Added a complete cross-computer handoff for rating feedback, future self-service training,
  guarded policy calibration/import, OLX activation, release transfer, and the remaining
  collector-screen contrast defect.
- Added previewable, audited source-evidence redaction with an approval-gated retention period,
  startup enforcement when enabled, and source rehydration when a listing is observed again.
- Replaced the platform-default desktop styling with a consistent hybrid interface: dark
  left navigation, light analytics workspace, responsive overview cards, modern controls,
  and a bundled Cyrillic-capable Inter font under the Open Font License.
- Added a dedicated laptop-search application icon to the window, packaged executable,
  installer, and shortcuts; new interactive installs select the desktop shortcut by default.
- Fixed clean Windows and CI packaging of the pinned OCR models: model preparation now
  locates and checksum-verifies the payload inside Paddle's official `_infer` archive
  directory, with regression coverage for both the official layout and corrupted content.
- Replaced scheduled backups with an explicit two-button workflow: create-and-verify now
  displays the exact path and writes a nearby new-computer `README.txt`; restore accepts a
  file from any folder, verifies it, and automatically protects the current database first.
- Bundled PaddleOCR 3.7, PaddlePaddle 3.3, and the pinned PP-OCRv6 detection and recognition
  model files in the Windows distribution, with checksum preparation, artifact inspection,
  and real packaged-inference smoke coverage.
- Gave the unpacked Chrome extension a stable public-key-derived ID and added desktop actions
  to open `chrome://extensions`, open the exact packaged extension folder, and copy the
  one-time pairing code without manual allow-list editing.
- Documented the proposed OLX access, retention, geography, time, notification, and rating
  acceptance policy together with a ready-to-send written approval request.
- Recorded that the published OLX approval email recipient no longer exists and that the
  official OLX Kazakhstan Help Center accepted the replacement request on 2026-09-08.
- Replaced hard-coded collector run limits with validated configuration and conservative,
  disabled-by-default values: 10 detail pages and a 10-second minimum navigation delay.
- Counted every search/detail navigation and timeout retry against one aggregate per-run
  budget, reducing remaining detail work when retries consume capacity.
- Added Telegram setup and background delivery: atomic Windows Credential Manager credentials,
  strict token and chat validation, private-chat discovery, bounded current Bot API messages,
  idempotent queue delivery, and explicit retryable versus terminal failure handling without
  secret-bearing errors or URLs. A verified reconnect retries only failed Telegram intents.
- Included the Telegram HTTP and Windows credential-vault dependencies in development bootstrap,
  Windows CI, and the packaged desktop application.
- Compiled the production Inno Setup 6.7.3 installer and passed an isolated lifecycle test covering
  install, packaged startup, legacy database import, Telegram vault access, in-place upgrade,
  second startup, stale-runtime cleanup, uninstall, and user-data retention across both upgrade
  and uninstall; kept the smoke-test runtime path below the legacy Windows path-length boundary.
- Selected a dedicated Google Chrome Manifest V3 extension as the autonomous OLX collector.
- Added the CTO-level extension specification covering system boundaries, authenticated
  loopback transport, collection state machine, privacy, failure handling, delivery stages,
  test matrix, and acceptance gates.
- Added the Stage A Chrome collector: a strict TypeScript Manifest V3 extension, one-time
  pairing popup, fixed loopback endpoint, versioned JSON contract, authenticated Python
  WebSocket server, replay rejection, message bounds, and disabled-by-default settings.
- Added Stage B passive OLX search/detail extraction, versioned sanitized fixtures captured
  from current public pages, strict origin and listing-identity validation, typed page-block
  failures, malformed-card tolerance, broad selector-drift stopping, and fixture tests.
- Added Stage C controlled sequential Chrome tabs, strict run messages, correlated
  summary/detail acknowledgements, database-backed deduplication, transactional ingestion,
  progress and cancellation, bounded navigation retry backoff, typed circuit breakers, and a
  manual visible-run diagnostic.
- Added cross-transport integration coverage proving that an unchanged repeat creates no
  duplicate while one later price change creates exactly one immutable price-history event
  and leaves SQLite integrity intact.
- Added Stage D desktop orchestration behind the disabled collection gates: the existing
  serialized scheduler now signals a long-lived collector runtime with a thread-confined
  database connection, persistent pause state, non-overlapping runs, clean shutdown, and
  reconnect-aware extension transport.
- Added an OLX collection screen with run-now, pause/resume, pairing-code copy, connection,
  last-success age, and actionable error state, plus matching health diagnostics.
- Added a dedicated GitHub Actions Node 22 gate for extension type-checking, building, and
  tests before Windows packaging starts.
- Added a locked Node dependency graph and one coherent Windows artifact containing both
  the desktop executable and rebuilt unpacked Chrome extension.
- Prevented PyInstaller from resolving native imports against unrelated tools on the build
  machine after an incompatible ambient ICU DLL was detected during packaged startup.
- Added atomic bounded listing batches and a 100,000-listing acceptance run proving crash
  rollback, replay deduplication, price-history integrity, and sub-second full projection on
  the current machine.
- Added installation, pairing, repair, emergency-disable, data-retention, and uninstall
  operating procedures.
- Validated PaddlePaddle 3.3 and PaddleOCR 3.7 locally on Windows CPU, disabled the broken
  oneDNN path, accepted the current nested result contract, and added a repeatable real-image
  hardware validation command with private model caching.
- Exposed live Chrome run phases, bounded progress, and cancellation in the desktop UI, and
  made dense seller, deal, backup, and tab navigation controls usable at 800x600.
- Curated the three preserved laptop model families from official manufacturer documents,
  made secure citation URLs mandatory, and kept unsupported liquidity labels unknown.
- Enforced the desktop-provided per-run detail-page cap inside the Chrome extension instead
  of merely validating and transmitting it, and made cancellation interrupt inter-page
  waits immediately.
- Updated GitHub Actions to their supported Node.js 24-based major versions so clean Windows
  release builds do not depend on deprecated action runtimes.
- Bundled the typed OLX extractor and message listener into one directly injected classic
  content script, removing the runtime module loader that left no message receiver in Chrome.
- Accepted Stage B/C in repeated bounded windowed Chrome runs and verified browser plus
  desktop-loopback restart recovery, SQLite deduplication, integrity, and foreign keys.
- Preserved PaddleOCR evidence by source-photo number and line confidence, including an
  explicit empty result for each photo on which no text was recognized.
- Restricted extracted image URLs to the observed HTTPS OLX CDN in the extension, JSON
  protocol schema, and desktop validation boundary before image downloading is connected.
- Added a caller-bounded OLX photo downloader that rejects redirects, oversized or mislabeled
  content and guarantees cleanup of each temporary image batch.
- Marked Chrome-collected listings as `unknown_seller` when the approved source supplies no
  stable identity, while preserving later manual seller decisions across observations.
- Added transactional, versioned persistence for structured Analyzer facts, conflicts, and
  curated knowledge provenance; uncalibrated confidence and rating remain explicitly unknown.
- Composed the temporary OLX photo batch, local OCR, Analyzer, cleanup, and persistence into
  one testable use case ready for a background post-ingestion worker.
- Added a durable per-snapshot analysis queue and a thread-confined background worker with
  restart recovery, seller-eligibility enforcement, idempotent analysis persistence, bounded
  retries, event-driven wakeups, and configurable photo/OCR resource limits.
- Added verified SQLite backup primitives with bounded retention; the final product workflow
  exposes them only through explicit manual creation and guarded restore actions.
- Added guarded startup cleanup for abandoned downloader-owned photo batches after an
  interrupted process, without traversing links or touching unrelated cache directories.
- Kept scheduled collection disabled while the external access, rate-limit, retention, and
  longer Stage D soak gates remain open.

All notable changes are documented here.

## Unreleased — 2026-09-05

- Add dedicated Hot (90–100) and Potential (70–89) listing screens, restricted to active
  seller-eligible records and ordered by rating, observation time, then price.
- Add a price-history screen with previous/current prices, percentage direction, observation
  time, and source opening.
- Treat listings without a stable seller identity as eligible in the general listing view,
  matching the documented safe seller policy.
- Add an in-application settings screen for validated search interval, notification rating,
  price-drop threshold, and city overrides. Writes are checked before atomic replacement and
  preserve unrelated local configuration sections.
- Record the user-confirmed Dell Latitude 7420 resale for 120,000 KZT, retaining its
  stable import identity and 107,000 KZT effective purchase cost. Existing imported
  deals are not overwritten; their outcomes can be edited through the Deals screen.
- Restore a Python 3.12 development environment on the replacement computer.
- Repair existing lint and strict typing failures: optional OCR import boundary,
  browser operation protocols, migration resource types, nullable monetary values,
  SQLite insert identifiers, and test fixture annotations.
- Normalize source formatting and SQL line wrapping without changing scoring policy.

## [0.1.0] - 2026-08-11

### Added

- Initial repository, package boundaries, and Python quality-tool configuration.
- Typed TOML configuration and safe SQLite connection policy.
- Rotating file logging foundation and application error taxonomy.
- Architecture decision record and staged delivery plan.
- Configuration-driven, manually invoked OLX.kz browser adapter based on verified public-page selectors.
- Initial transactional SQLite migration for listings, history, analyses, notifications, deals, settings, cache, and logs.
- Transactional listing repository with content-hash deduplication and append-only price history.
- Strict KZT price normalization and OLX summary/detail identity validation.
- Evidence-first Analyzer that preserves source provenance and flags conflicting values.
- Median/IQR market-price estimator with explicit outlier and insufficient-data handling.
- SQLite backup creation with integrity verification and bounded retention.
- Idempotent, durable notification queue with explicit delivery state transitions.
- Explainable, policy-driven score aggregation with bounded 0–100 results.
- Local PaddleOCR 3.x adapter with validated recognition-line provenance.
- Versioned, immutable Knowledge Base loader with duplicate-alias protection.
- Serialized background scheduler with manual-run requests and isolated callback failures.
- Deterministic listing-analysis service combining text, OCR provenance, and curated knowledge.
- Deal economics, negotiation signals, history schema, and user-provided seed deal dataset.
- Historical-deal storage accepts unknown sale prices and specifications without inventing values.
- Seller Intelligence with durable seller history, manual blacklist/whitelist precedence, explainable commercial scoring, and an early gate that avoids image/OCR/deep analysis for filtered sellers.
- Initial PySide6 Seller Management screen with filters, explainability, profile opening, and manual blacklist/whitelist controls.
- Desktop application shell with an operational overview and Seller Intelligence metrics.
- Deals desktop screen and transactional history for actual costs, outcomes, and negotiation facts.
- Current listings desktop screen with eligibility-aware filtering and source-link opening.
- Explicit, validated, idempotent import of the three user-provided historical seed deals.
- Fact-based actual discount, all-in cost, realized profit, and ROI in Deals and Overview.
- Auditable deal lifecycle updates and append-only repair, upgrade, risk-reserve, and other costs.
- Manual deal-economics calculator for asking and negotiated scenarios with feasibility reporting.
- Desktop backup management with integrity/schema validation, retention, confirmed restore, and pre-restore safety copies.
- Operational diagnostics for database, migrations, backups, disk, and optional components, plus configured secret redaction in rotating logs.
- Windows/Python 3.12 continuous integration with UTF-8, compilation, test, static-analysis, UI-smoke, and wheel-build gates.
- Fault-injection coverage proving listing ingestion rolls back current state, snapshots, and price history atomically.
- Configurable single-instance process locking and graceful Windows system-tray lifecycle.
- Validated partial `config/local.toml` overrides with unknown-key rejection and a safe example file.
- Bounded cancellable background tasks and staged diagnostics progress using worker-owned SQLite connections.
- Eligibility-safe Windows tray delivery for durable pending notifications with deferred and failed states.
- Packaged immutable assets, per-user `%LOCALAPPDATA%` runtime storage, and verified non-destructive legacy database import.
- Reproducible Inno Setup compilation and an isolated installer lifecycle smoke test covering install, packaged startup, database migration, uninstall, and user-data retention.
- Confirmed Acer Swift 3 resale outcome: 52,000 KZT sale price, 17,000 KZT realized profit, and approximately 48.57% ROI on 35,000 KZT all-in cost.
- Reproducible PyInstaller `onedir` Windows development builds with distribution validation, ZIP artifact, and SHA-256 digest.
- Packaged-executable smoke testing with isolated per-user data and non-destructive legacy-import verification.
- Single-source semantic release version exposed through package metadata, Qt, window title, and diagnostics.
- Non-admin Inno Setup installer contract with stable upgrades and guaranteed retention of per-user application data.
- Clean-Windows handoff documentation, preserved source specification, future-Codex instructions, and a reproducible development bootstrap.

### Changed

- Documented that the official OLX API cannot retrieve third-party listings and is not a valid primary source for the required market monitor.

### Deferred

- All OLX-specific parsing until the real external contract and permissions are verified.