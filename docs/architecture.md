# Architecture Decision Record — Foundation

## Chosen architecture

The application will use a modular monolith with Clean Architecture boundaries:

```text
PySide6 presentation → application use cases → domain
                         ↓                    ↑
                 infrastructure adapters ─────┘
```

The UI never talks to SQLite, Playwright, PaddleOCR, or Telegram directly. Use cases depend on ports; infrastructure provides adapters. This keeps the OLX adapter replaceable and lets parser/OCR/rating logic be tested with fixtures.

## Technology decisions

| Concern | Decision | Reason |
| --- | --- | --- |
| Desktop UI | PySide6 | Native-quality Windows desktop UI, tray support, background tasks, maintained Qt binding. |
| Persistence | SQLite in WAL mode via stdlib `sqlite3` + ordered packaged SQL migrations | This is the implemented path: short explicit transactions plus the custom migration runner. SQLAlchemy/Alembic remain dependencies but are not the active persistence/migration mechanism. |
| OLX integration | Dedicated Chrome Manifest V3 extension plus authenticated loopback transport | The official API cannot read other sellers' listings; a replaceable browser collector supplies observations while the desktop remains the trusted system of record. |
| OCR | PaddleOCR adapter | Required by the SRS; runs only after original images are obtained. |
| Secrets | OS credential vault (`keyring`) | Telegram token and chat ID must not be in config, database dumps, or logs. |
| Background work | One orchestrated search run; bounded worker pool | Keeps UI responsive and ensures SQLite writes remain serialized/short. |

## Lifecycle and reliability model

`discovered → fetched → extracted → analyzed → scored → notification_decided → completed`

Each stage records a durable outcome. Failed individual advertisements remain retriable and do not abort a search run. Pause stops new browser and analysis work after the current safe unit; Resume starts a fresh deduplicated browser pass and continues the durable analysis queue. Cancel and Exit interrupt photo/OCR work between images, return the claimed job to the durable queue without consuming a retry, then release resources. PaddleOCR runs with a bounded CPU-thread budget so native inference does not starve the Qt event loop.

SQLite backups use the online backup API and are accepted for restore only after integrity and migration-version checks. Restore is explicitly confirmed in the UI, first snapshots the current database, then restores through the already-open SQLite connection and reapplies any missing packaged migrations. A failed restore attempts automatic rollback from the protected safety copy.

Backups are intentionally manual. The application creates one only after the user presses the
backup button, immediately validates it, and writes recovery instructions in the same folder.
Restore accepts a selected file from any location, validates it before replacement, creates a
protected safety copy of the active database, and rolls back to that safety copy on failure.

Operational diagnostics are read-only except for a SQLite write probe enclosed in a savepoint and rolled back before completion. Dependency checks inspect local module availability without importing heavy OCR engines, accessing OLX, or downloading anything. Rotating logs apply configured key-based secret redaction before formatting and writing each record.

Desktop process ownership uses Qt's crash-aware lock file beside the configured SQLite database. This prevents two application processes from writing the same local state while allowing stale locks to be recovered. The optional system-tray controller is a presentation adapter: it owns no business state, and its explicit exit path closes the window before the composition root closes SQLite and releases the process lock. Close-to-tray is enabled only when a system tray is actually available.

Configuration has one immutable, versioned default file and an optional ignored local override. The loader performs a recursive known-key merge before typed validation; unknown sections and keys fail startup instead of being silently accepted. Secrets are outside both files.

Installed binaries and immutable defaults/seed resources are versioned together. Mutable state follows the Windows per-user convention under `%LOCALAPPDATA%\AI Laptop Hunter`; SQLite and caches are never placed in roaming or cloud-synchronized folders. A one-time legacy import uses SQLite's online backup API into a unique temporary file, verifies integrity and known migration history, then atomically publishes it. It never overwrites the destination or deletes the source. CI inspects the built wheel for all required runtime assets.

The desktop development artifact uses PyInstaller's default `onedir` model with a dedicated `_internal` contents directory. This avoids one-file temporary extraction and makes DLL/data inspection and incident diagnosis straightforward. Telegram HTTP, Windows credential-vault, PaddleOCR, PaddlePaddle, and the two pinned PP-OCRv6 model sets are included. CI validates required files, starts the packaged executable against isolated data, verifies non-destructive legacy import, SQLite integrity, and packaged OCR inference, then publishes a ZIP and SHA-256 digest. The personal-use build remains unsigned by product decision; trusted code signing becomes mandatory only for a future public release.

Release identity has one source in `ai_laptop_hunter.__about__`. Python packaging, the Qt application, diagnostics, frozen executable, and installer consume that value rather than maintaining independent version strings.

The personal installer uses Inno Setup in non-administrative mode and installs binaries under `%LOCALAPPDATA%\Programs`. Its stable AppId supports in-place upgrades. Installer deletion directives are scoped exclusively to `{app}`; application data is in a separate directory and no uninstall-data deletion section exists. The build reads the application version from the same Python source, validates PE identity/size, produces a separate SHA-256 digest, and runs an isolated install/startup/migration/in-place-upgrade/second-startup/uninstall lifecycle test. The test proves stale runtime cleanup and application-data retention across both upgrade and uninstall. Authenticode signing remains unavailable until a trusted certificate is supplied.

Long presentation operations use a bounded Qt thread pool with explicit progress, success, failure, cancellation, and completion signals. Cancellation is cooperative and checked at safe stage boundaries. Worker operations own their SQLite connections; connections created on the UI thread are never reused across threads. The desktop exit path cancels queued work and waits for active work before database shutdown.

Configured city filtering is applied to normalized search-card locations before a detail page
is requested. Out-of-area summaries therefore do not enter persistence, photo download, OCR,
analysis, scoring, or notification processing. Existing historical records are retained.
The runtime also pushes the laptop category, one city per search, optional price bounds, and
newest-first ordering into OLX's public search URL. A local price check remains beside the city
check because a public search may still return an unexpected card.

## Database design

`advertisements` is the mutable current projection keyed by the verified OLX listing ID. Immutable evidence/history is append-only: `listing_snapshots`, `price_history`, `analysis_runs`, and `notifications`. This resolves a contradiction in the SRS: a single current advertisement record is retained while price/text/photo changes must be auditable and ratings recalculated.

Core tables for the first migration:

- `advertisements`: current OLX state, listing identity, status, latest score/confidence.
- `listing_snapshots`: raw retrieval metadata, source timestamp, content hash, and normalized payload version.
- `price_history`: old/new amount, currency, observed timestamp, change percentage.
- `analysis_runs`: versioned extraction/rating result plus explanations and nullable confidence.
  Structured extraction may be persisted before rating calibration; in that state both rating
  and confidence remain `NULL` and the explicit rating version records that policy is pending.
- `notifications`: idempotency key, channel, delivery status and timestamps.
- `deals`, `settings`, `knowledge_cache`, `application_logs`, `schema_version`.

Required indexes: listing ID (primary key), normalized model, CPU, city, score, last observed timestamp, price-history listing/time, and notification idempotency key. Images and OCR intermediates are not stored in SQLite by default; only retained evidence explicitly required for explainability may be stored under an application-controlled cache with retention policy.

## Price intelligence safety

The currently implemented primitive estimates only from caller-defined comparable prices that
remain seller-eligible. Listings of blacklisted or automatically filtered commercial sellers are
never passed to the estimator, calibration, deal economics, negotiation intelligence, rating, or
notifications. The primitive uses median/IQR filtering and returns no estimate when evidence is
insufficient.

The planned deal-intelligence v1 keeps market evidence local and same-city. It does not pool
Ekibastuz with optional Pavlodar/Aksu, Astana, or Almaty markets automatically. Summary-only
hardware is lower-confidence evidence than detail/OCR-confirmed hardware. Historical closed-sold
deals receive confirmed-sale weighting only when the individual record has sufficient city,
actual sale-time, and comparable hardware metadata; the current three seed imports do not
automatically satisfy that contract.

Bounded newest-first search cannot prove that a missing listing sold. v1 therefore stores
first/last-seen evidence but does not infer sale, time-to-sale, or liquidity from disappearance.
The deterministic robust-price draft (IQR + evidence/source/similarity/recency weights +
weighted lower quantiles) is specified in `DEAL_RANKING_ALGORITHM_V1_DRAFT.md`; its numeric
heuristics remain versioned bootstrap assumptions until validated.

## Seller Intelligence and early filtering

The pipeline boundary is `basic listing parse → stable seller identity → Seller Intelligence → image download/OCR/analyzer`. It records a minimal listing and seller observation before deciding eligibility, so filtered listings are auditable but do not consume image, OCR, or deep-analysis resources.

The current Chrome contract supplies no stable seller identity. Its ingestion path therefore
stores `unknown_seller`, which remains eligible for user review and later analysis without
claiming that the seller passed classification. Once a listing is associated with a seller,
subsequent observations preserve the persisted manual or automatic decision.

`sellers` is the current projection: platform identity, display data, observed counters, latest commercial score/confidence, manual statuses, and notes. `seller_observations` is append-only history of seen listings and their eligibility outcome. `seller_classifications` records automatic and manual decisions with explainable reasons. Existing `advertisements` retain history and gain an optional seller link plus eligibility status/reason; no old user data is deleted.

Identity priority is: source-supplied stable platform seller ID, then canonical profile URL. A display name is never used as an identity key because names can change and collide. If neither stable value is actually supplied, the listing remains eligible with `unknown_seller`; it is not automatically blocked or merged. The current verified OLX extraction contract has no seller fields, phone number, profile inventory, or photo-background evidence, so none of those are assumed.

The detector combines configured signals: observed listing volume, laptop volume, repeated title/description fingerprints, title-pattern variety, observed 30-day frequency, and configured commercial phrases present in source-provided text. Score and confidence are separate. Whitelist has priority over blacklist, which has priority over automatic classification. Active-listing counts currently mean listings observed as active by this application; deletions are not inferred until an approved source supplies removal information.

## Rating safety

The existing generic Rating Engine accepts named, policy-supplied adjustments rather than
embedding unexplained coefficients in code. Its output includes the starting score, each
adjustment and unknown factors.

The bootstrap product direction does **not** require hundreds of labels before usefulness.
Stages 1–4B now implement hardware normalization, same-city market evidence/quick-sale ranges, and
a pure deterministic evaluator combining cost reserves, liquidity priors, evidence confidence,
seller eligibility, hard rejects, scarcity and explainable deal bands. Stage 3 deliberately does
not mutate the legacy numeric rating projection; Stage 4A stores append-only batch/history records
and wires Hot/Potential to the latest deal band. Stage 4B supplies versioned current-snapshot
condition assertions and persisted seller risk without changing Stage 3 thresholds. Human labels
later calibrate/personalize the policy and may never be replaced by the system's own predictions.
Any learned policy requires an untouched identity/time holdout before activation.

Manual rating feedback is append-only. Each decision stores the listing, one of four product
labels, a structured main reason, optional notes, and its creation time. The current label is
derived from the latest event, preserving earlier judgements for later calibration review.

Source-evidence retention runs as a single audited SQLite transaction. Once its approval gate
is enabled, expired titles, descriptions, listing URLs, and photo URLs are redacted while
content hashes, normalized facts, price history, timestamps, and user-owned deal data remain.
Re-observing an active redacted listing restores its current public source fields through the
normal ingestion path. The job is disabled until OLX confirms the exact retention period.

## Notification delivery

Notification intent is durable before delivery and idempotent by key. The Windows dispatcher reads only pending Windows intents whose current listing is still seller-eligible, then hands a bounded batch to the Qt tray on the UI thread. A missing tray defers without state loss; a sender exception records failure evidence; successful Qt handoff transitions pending to sent exactly once. Telegram uses the same seller-safe queue projection on a background thread with its own SQLite connection. Its token and chat ID are stored as one versioned secret in Windows Credential Manager, Bot API errors are sanitized, temporary failures remain pending for the next cycle, and credential/destination failures are retained as terminal evidence. A successful setup or reconnect resets failed Telegram intents only, then wakes delivery. Live setup and test-message delivery passed on the target Windows computer on 2026-09-09.

Stage 4B projects the first evaluation of each contiguous Hot interval into one Windows and one
Telegram intent bound to that exact evaluation. Startup/refresh reconciliation recovers missing
intents after a crash without duplicating Hot → Hot alerts. Migration 0012 adds nullable
`deal_evaluation_id` and `superseded_at`; stale pending Hot intents are superseded when the latest
band leaves Hot or seller eligibility is lost. Legacy rating notifications retain their schema
and delivery behavior.

## Deal economics and negotiation safety

An asking price is a seller's request, not a completed-deal price. The decision model separately represents asking price, a user-provided/calibrated negotiated price, repair and upgrade costs, risk reserve, quick-sale value, maximum safe purchase price, expected profit, and ROI. Negotiation signals are stored as evidence only: no fixed percentage discount is inferred from a word such as "торг" or from the three seed examples. Historical outcomes are retained for later calibration.

User-provided seed deals enter SQLite only through an explicit, schema-validated import action. Each record has a stable nullable import key and source label, so retries are idempotent and manually entered deals remain unaffected. Seed records are historical calibration evidence and are not automatically mixed into live
comparable-listing price samples. A future closed-sold record may become a high-quality comparable
only when that individual record has sufficient city, actual sale-time, and comparable hardware
metadata. The current imported seeds remain excluded until those requirements are met.

`deals` remains the current projection, while `deal_events` is an append-only audit journal for creation, outcome changes, and added costs. Updating a sale result or recording a repair changes the current projection and appends its event in the same SQLite transaction. Existing records receive a baseline event during migration rather than being rewritten or deleted.

## OCR privacy and contract

OCR uses the local PaddleOCR 3.x pipeline, not its hosted API. The adapter reads only local
image files and returns validated non-empty text lines with their source-photo number and
PaddleOCR confidence. The document retains an explicit result for every input photo,
including photos with no recognized text, while the Analyzer receives the combined text in
source order. Local paths are not evidence and are not persisted. Images remain temporary
input artifacts and must be deleted by the caller after processing.

Before any future image download, both extension extraction and the desktop protocol restrict
photo URLs to the observed HTTPS OLX image CDN (`*.apollo.olxcdn.com`). This boundary prevents
page-controlled image fields from turning the local OCR pipeline into an arbitrary network
client. The downloader additionally rejects redirects, unexpected HTTP/media responses,
oversized content, and mismatched image signatures. It yields a source-ordered batch inside a
scoped temporary directory that is removed on success or failure.

Every newly created listing snapshot receives one `analysis_jobs` row in the same ingestion
transaction. The analysis worker owns a separate SQLite connection, claims eligible work in
source order, and runs photo download, local PaddleOCR, deterministic extraction, and versioned
persistence sequentially. Event wakeups avoid idle polling; a stored retry deadline handles
bounded retries. Startup returns interrupted `running` jobs to `pending`, while idempotent
analysis persistence prevents a crash between analysis storage and queue settlement from
duplicating an analysis run. Current seller eligibility is checked again at claim time, so a
new blacklist or commercial classification prevents image download and OCR. The worker and
collector remain disabled by default until their shared OLX operating-policy gate is closed.
On worker startup, abandoned `listing-*` photo directories are removed only when they resolve
directly inside the dedicated cache and are neither links nor junctions; unrelated files and
directories are left intact.

## OLX integration feasibility — verified 2026-08-11

The official OLX API is not a viable primary source for this product: OLX's FAQ states that API clients cannot read other people's advertisements and can manage only advertisements belonging to the authorized account. Its Developer Portal requires a registered, approved application before client credentials are issued. The API can therefore be used only for a future owner-account feature, which is out of scope for version 1.0.

Sources: [OLX API FAQ](https://developer.olx.kz/kz/articles/faq), [API access process](https://developer.olx.kz/kz/articles/getting-access-to-api), [API terms](https://developer.olx.kz/doc/regulations.kk.pdf?v49=).

The correct next decision is external, not technical:

1. **Recommended:** request written approval from OLX for a rate-limited public-listing monitoring integration or a suitable partner API.
2. Configure the existing Chrome collector with the approved request rate, retention rules,
   and scope only after OLX provides them.
3. If approval is unavailable, automatic market monitoring cannot be released under the
   current product scope.

`robots.txt` is a crawler directive, not permission to automate collection. It is not treated as authorization.

The proposed scope, provisional limits, retention policy, rating acceptance targets, and exact
questions for OLX are maintained in [OLX_OPERATING_POLICY.md](OLX_OPERATING_POLICY.md). The
runtime reads its per-run ceilings from validated configuration; scheduled collection remains
disabled, and an aggregate limiter that counts retry navigations will be added only against the
rate OLX approves.

## Current OLX adapter boundary

A configuration-driven Playwright adapter exists for explicit manual runs. It extracts the category-card URL, title, price, location/date text, preview image URL, and listing-page title, price, description, publication text, and photo URLs using the currently recorded public-page selectors. It validates the OLX host and derives identity only from the verified listing URL format.

This legacy adapter remains available only for explicit developer diagnostics. The Chrome
collector below owns the implemented retry, cancellation, browser lifecycle, and end-to-end
path. Scheduled collection remains disabled because no approved request rate or retention
policy is recorded. Neither adapter extracts seller identity, profile inventory, phone data,
removal state, or photographic-background signals. Those contracts require permitted real
fixtures and an approved operating policy.

## Chrome collector decision — 2026-09-05

The product will use a dedicated Google Chrome profile and a private Manifest V3 extension
for autonomous OLX page collection. The extension is an infrastructure adapter: it owns
controlled OLX tabs and verified DOM extraction, while the Python desktop application owns
configuration, scheduling, validation, persistence, seller gating, OCR, analysis, scoring,
and notifications. Communication uses an authenticated, versioned loopback protocol bound
to `127.0.0.1`; Native Messaging is retained as a fallback deployment option.

Manifest content scripts are classic scripts, while the extractor is maintained as typed
modules. The build therefore uses esbuild to produce one self-contained classic bundle that
Chrome injects directly into OLX pages. Parser modules are not web-accessible resources.
This avoids runtime module-loading races and keeps the page-facing extension surface narrow.

The detailed contract, security boundary, stages, failure model, and acceptance criteria are
defined in [CHROME_EXTENSION_SPEC.md](CHROME_EXTENSION_SPEC.md). Fixture-backed parsing,
circuit breakers, payload validation, bounded windowed end-to-end runs, and restart recovery
passed on 2026-09-07. Automated collection stays disabled until OLX access, request-rate,
retention, and longer-soak gates are recorded. The extension never solves CAPTCHA, conceals
automation, rotates proxies, contacts sellers, or reads unrelated browser tabs.

## Collector protocol 2.0 and summary-first detail planning

The installed build last verified in visible Chrome uses protocol 1.0. Source now implements
strict protocol 2.0; visible Windows+Chrome v2 acceptance is pending. A 2026-09-19 live incident
proved that JSON shape alone is insufficient: an older cached extension used different progress
semantics while reporting the same protocol/client version.

Protocol 2.0 requires client version `0.2.1`, contract `summary-detail-plan-v1`, build identity
`hunter-collector-0.2.1-plan-v1`, and all three capabilities: `summary_phase`,
`ordered_detail_plan`, `strict_detail_plan`. Invalid or unknown hello fields are rejected before
`connected=True` and before `run_requested`; the pairing token and extension ID remain reusable.

The flow is `listing_summary` -> `summary_ack` for every unique summary, then
`summary_phase_complete` -> one `detail_plan` containing ordered listing IDs, then planned
`listing_detail` -> `listing_accepted`. The Stage 5 planner uses existing city/price/fingerprint
eligibility and discovery order, capped by `max_detail_pages`. Summary evidence persists even when
no detail is planned. No detail can be ingested before the plan or outside it. An explicit desktop
plan position
accepts only the next ID and advances after successful ingestion; rejected details have no
persistence or counter effects. An unavailable planned detail stops Chrome at the accepted
prefix: `results_exhausted` below the aggregate attempt budget, `request_budget_exhausted` only
at actual aggregate budget exhaustion. The issued plan count remains unchanged.

Progress exposes `phase`, `discovered_count`, `planned_count`, `detail_count`,
`processed_count`, and `detail_budget`; UI `completed/total` means processed details/configured
detail budget in every phase. Completion reports the same counts and exhaustion reason. The
provisional envelope is one search page per run; Stage 5 selects the first configured city when
several are enabled. Only after visible Stage 5 acceptance, Stage 6 will add deterministic Hunter
pre-ranking, 8+2 exploit/explore, and city rotation while keeping the one-page envelope.

Any future summary-market table is source evidence for retention purposes. Source title/URL and
other retained source fields follow the same approval-gated redaction policy; permitted
non-identifying derived aggregates may outlive raw evidence only when the retention policy allows
that distinction.

The `deal_policy.v1` and `hardware_catalog.v1` resources are validated runtime assets and are
included in wheel and PyInstaller distribution checks. Hardware catalog data feeds CPU/GPU
normalization; Stage 2 activates same-city market estimation, Stage 3 activates pure
policy-driven deal evaluation, Stage 4A persists versioned evaluations and the Hot/Potential UI
projection, and Stage 4B adds condition/seller evidence plus recoverable Hot notifications.
