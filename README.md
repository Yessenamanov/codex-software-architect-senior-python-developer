# Cookie Fresh

Current development candidate: **0.2.2**. The package, desktop window, diagnostics, executable, and installer read this version from one source file. Cookie Fresh Collector is **0.2.3** (`cookie-fresh-collector-0.2.3-plan-v1`); protocol **2.0** and contract `summary-detail-plan-v1` are unchanged. The rebrand candidate is not yet installed/live accepted.

The Python package `ai_laptop_hunter`, database filename `ai_laptop_hunter.sqlite3`, and existing credential/data/install identifiers remain internal compatibility details. Fresh data uses Cookie Fresh naming; an existing legacy data root is reused rather than migrating or overwriting it. See [the canonical context](PROJECT_CONTEXT.md) for owner decisions and the current scope.

Local Windows application that monitors OLX laptop listings and highlights listings that may be undervalued. The program supports human decisions; it never purchases or contacts sellers automatically.

## Status

The project now includes durable listing history, dedicated hot and potential opportunity
views, a price-change journal, explainable market and deal-economics primitives, a local OCR
adapter, and Seller Intelligence. Seller Intelligence applies manual whitelist, manual
blacklist, then a conservative automatic commercial-seller policy before expensive
image/OCR/analysis work. The collector is enabled by default and becomes available after the packaged Chrome
extension is loaded/reloaded and paired with the desktop app.
The selected collection architecture is a dedicated Google Chrome Manifest V3 extension
connected to the local desktop application through an authenticated loopback protocol.
Controlled Stage C runs, transactional deduplication, and the Stage D
scheduler and health UI are implemented. Stage B/C passed repeated bounded acceptance in a
dedicated windowed Chrome for Testing profile on 2026-09-07. Browser and desktop-loopback
restart recovery also passed. Installed live acceptance remains separate from source verification. The implementation contract is documented in
`docs/CHROME_EXTENSION_SPEC.md`.

The collection screen mirrors the live run phase and bounded completed/total counts, shows
an indeterminate state while Chrome prepares the run, and provides explicit cancellation.
Dense action groups use multi-row layouts at smaller desktop window sizes, while the
scrollable left navigation keeps every screen reachable.

The desktop uses a dark left navigation rail with a light analytics workspace, responsive
overview cards, and one consistent control/table theme. A bundled Inter variable font keeps
Cyrillic rendering deterministic in source and packaged runs; its Open Font License is
distributed with the application. The application, installer, and shortcuts use the same
approved cookie/radar/laptop icon derived from the owner-supplied PNG.

## Prerequisites

- Windows 10/11
- Python 3.12 or 3.13
- Git

Moving to a new computer? Start with the [clean Windows handoff guide](docs/FRESH_WINDOWS_HANDOFF.md). The original project specification is preserved as [docs/SRS.md](docs/SRS.md), and `AGENTS.md` tells a future Codex session how to continue without assuming that tools are already installed.

For the exact current runtime state, read [CURRENT_STATE](docs/CURRENT_STATE.md). The accepted
deal-intelligence design is specified by
[the ranking algorithm](docs/DEAL_RANKING_ALGORITHM_V1_DRAFT.md) and
[the expanded knowledge draft](docs/COOKIE_FRESH_KNOWLEDGE_V1_EXPANDED_DRAFT.md). Human labels are
later personalization/calibration evidence; they are not a prerequisite for bootstrap usefulness.
For the feedback/export path, read
[the rating and continuation handoff](docs/RATING_TRAINING_HANDOFF.md).

## Setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
pytest
```

On a clean computer, the repository also provides a reproducible bootstrap after Git and Python 3.12 are installed:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\bootstrap_development.ps1 -WithPackaging
```

Optional integrations are installed only when their adapters are implemented:

```powershell
python -m pip install -e ".[olx,ocr,notifications,dev]"
playwright install
```

Validate the local CPU OCR runtime and download its models into the ignored private cache:

```powershell
python scripts/validate_paddle_ocr.py
```

The validation uses the basic PaddleOCR package required by the OCR pipeline. It checks a
real generated image and keeps downloaded models out of Git. Current Windows CPU builds use
the stable non-oneDNN inference path because PaddlePaddle 3.3 cannot execute the current OCR
models through oneDNN reliably. OCR output preserves the 1-based source-photo order and
confidence of every recognized line, including an explicit empty result for a photo with no
recognized text; temporary image paths are never retained as evidence.

The OLX photo downloader is bounded by configured count, per-image, total-byte, and timeout
limits. It accepts only the observed OLX image CDN, rejects redirects and content whose
signature disagrees with its declared image type, and removes each temporary batch when the
caller exits. New immutable snapshots enter a durable SQLite analysis queue in the ingestion
transaction. A low-overhead background worker recovers interrupted jobs, processes eligible
listings sequentially, and retries individual failures a bounded number of times without
blocking collection or the UI. The photo/OCR worker remains an optional, separately configured component.

Structured Analyzer output can already be stored against the exact immutable listing snapshot.
The record includes analyzer/rating-policy versions, fact sources, conflicts, curated knowledge
citations, and OCR character count. The legacy numeric rating/confidence fields remain independent
and may be empty. Deal-intelligence Stages 1–4B provide runtime hardware normalization,
same-city quick-sale estimation, pure deterministic deal bands, append-only evaluation history,
and Hot/Potential screens backed by the latest persisted band. Versioned condition assertions
from the current detail snapshot feed the evaluator; absent or stale analysis stays low-confidence.
Persisted Seller Intelligence supplies seller risk. Bootstrap usefulness does not depend on manual
labels.

The OLX collector defaults to one cycle every 15 minutes,
one search page, at most 10 detail pages per cycle, and at least 10 seconds between navigations.
Protocol 2.0 stores all valid summaries from that page, then opens details only in the desktop's
ordered plan (accepted Stage 6 pre-ranking, capped by the configured detail budget). These bounded defaults remain unchanged. There is no OLX response/reference field or
approval gate; Chrome extension pairing and the extension allowlist remain required.

## Seller Intelligence

`[seller_intelligence]` contains the reviewable commercial-seller policy and all thresholds. An automatic result is explainable and never derived from one word alone. The priority is: manual whitelist, manual blacklist, then automatic classification. Commercial or blacklisted sellers are retained as minimal technical observations for future de-duplication, but are excluded from image download, OCR, analysis, price samples, deal scoring, negotiation intelligence, and notifications.

The current verified OLX adapter does not extract a seller ID, seller profile, phone number, profile inventory, or photo-background data. Consequently, it cannot merge a seller unless a future approved source provides a stable seller ID or profile URL. No OLX seller selector is guessed.

## Launch the current desktop screen

After installing the project dependencies, run:

```powershell
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m ai_laptop_hunter.presentation.main
```

The desktop application starts at **«Обзор»**. **«Горячие»** shows active seller-eligible
listings rated 90–100, while **«Потенциальные»** shows ratings 70–89. Both support a local
search and preserve rating-first ordering. **«История цен»** displays every recorded price
change with the old price, new price, percentage and source link. **«Объявления»** deliberately
separates records eligible for analysis from filtered technical evidence. **«Продавцы»** and
**«Сделки»** provide local seller and deal workflows. The Deals tab records actual
asking/purchase/sale prices, combined known costs, negotiation facts, status, and notes. It
does not invent missing values or turn one record into a market norm.

On a new computer, **«Начало работы»** presents one checklist for Chrome, the packaged
extension, Telegram, a verified backup, and the desktop-extension connection. The
**«Мои оценки»** tab records an append-only user judgement and main reason for every
eligible listing. The visible 300-example progress remains a robust future calibration target,
not a gate that must be completed before Cookie Fresh becomes useful. The
**«Конфиденциальность»** tab previews source evidence due for redaction; execution follows the local retention enable flag and configured period.

The **«Настройки»** tab edits the local search interval, minimum notification rating,
minimum price-drop percentage, comma-separated city list, and optional **Цена от / Цена до**.
Values are validated before
the local override is replaced, unrelated overrides are preserved, and the application tells
the user when a restart is required. The same tab connects a personal Telegram bot: the user
messages the bot once, pastes the BotFather token, and the application discovers the private
chat and verifies it with a test message. The token field is cleared immediately and the token
plus chat ID are stored together in Windows Credential Manager, never in TOML or SQLite.

The Deals tab also has an explicit **«Импортировать 3 примера»** action. It imports the user-provided Lenovo, Acer, and Dell history from `resources/seed_deals.json`. Stable import keys make the operation safe to repeat: existing records are skipped, never duplicated. The imported records remain calibration seeds. They must not become live market-price samples
unless that individual record has sufficient city, actual sale-time, and comparable hardware
metadata.

For completed records, the UI derives actual discount, all-in cost, realized gross profit, and ROI strictly from saved facts. If purchase or sale price is unknown, dependent results remain unknown. The Overview shows only confirmed realized profit from `closed_sold` records.

An existing deal can be moved through its lifecycle, assigned an actual sale price, and receive additional repair/upgrade/other costs. Every outcome change and added cost is written to an append-only event journal displayed below the selected deal; prior events are not overwritten.

The **«Оценка сделки»** tab is a manual scenario calculator. It keeps asking price, explicitly estimated negotiated price, quick-sale value, repairs, upgrades, other costs, risk reserve, and desired profit separate. It reports maximum safe purchase price, profit, ROI, and whether the requested target is feasible. It does not fabricate Negotiation Potential or market value.

The application creates backups only when the user presses **«Создать копию сейчас»**.
Every copy is transactionally consistent, checked for integrity and schema compatibility,
and stored under the selected product-data root in `backups`; fresh installations use
`%LOCALAPPDATA%\Cookie Fresh`. Existing legacy data roots are retained for upgrades. A UTF-8 `README.txt` beside the copies explains how to restore on a
new computer. **«Восстановить из файла»** accepts a copy from any folder, verifies it before
use, asks for confirmation, and first creates a protected safety copy of the current database.
If restore fails, the service attempts to put that safety copy back automatically.

The **«Диагностика»** tab checks SQLite integrity, foreign keys, packaged migrations, a rolled-back write probe, the latest backup, available disk space, and optional runtime components. It never starts OLX collection or downloads OCR models. Application logs rotate under `logs/`, and configured secret fields such as tokens, chat IDs, and passwords are redacted before they reach disk.

The **«Сбор OLX»** tab can run **«Проверить автоматику без OLX»** at any time. This
executes 102 complete protocol and ingestion cycles in a disposable database, including 100
unchanged observations and one price change, then checks deduplication, price history,
SQLite integrity, and foreign keys. It makes no network request and never touches the user's
database. Passing this check proves the desktop automation path; live-page acceptance remains a separate installed verification step.

The **«Сбор OLX»** screen edits the maximum detail pages per run, minimum delay, and
source-evidence retention period. **«Включить автоматизацию»** restores collection after an
explicit local disable; it requires no OLX response/reference. Settings apply after restart.
**«Выключить автоматизацию»** stops new work and persists the disabled collection state;
already enabled retention remains active for previously collected evidence.

Diagnostics run in a bounded background thread with visible stage progress and cooperative cancellation. Each run owns and closes its SQLite connection; the UI thread never lends its connection to a worker. Live collection and photo/OCR analysis also run outside the UI thread. Pause stops new browser and analysis work after the current safe unit; Resume continues through a fresh deduplicated browser pass; Cancel and Exit stop intake and interrupt image work at the next image boundary. Interrupted durable jobs return to the queue without consuming a retry. PaddleOCR is limited to two CPU threads to preserve UI responsiveness on ordinary laptops. Application exit requests cancellation and waits for workers before closing durable state.

The collector opens one owner-enabled city/search per run and rotates after success.
Optional price bounds and OLX's **Самые новые** order are included in those public URLs.
Search-card city and price are checked again before detail pages. Rejected listings are not
persisted or sent through photo download, OCR, analysis, rating, or notifications. Existing
historical records remain.

On Windows, only one process may own the configured local database at a time. When the system tray is available, closing the main window hides it there; **Выйти** in the tray menu performs a graceful application shutdown and closes SQLite. All tray and single-instance behavior is controlled by `[desktop]` in configuration. If a tray is unavailable, closing the window exits normally instead of leaving an invisible process.

Pending `windows` notifications are delivered through the existing Qt system tray only for listings that remain Seller-Intelligence eligible. Successful handoff to Qt is recorded as `sent`; this does not claim that the user read the notification. If the tray is unavailable, the intent remains `pending` for retry. Sender exceptions are persisted as `failed` evidence instead of deleting the intent. Telegram follows the same eligibility and idempotency rules in a low-overhead background runtime. Temporary Bot API failures stay pending; terminal credential or destination failures remain recorded until a verified reconnect safely retries Telegram intents. Setup and test-message delivery passed with the user's bot on the target Windows computer on 2026-09-09.

Stage 4B `deal_hot` intents follow a persisted non-Hot → Hot transition, refer to its exact deal
evaluation, and are reconciled after startup/refresh so a crash cannot permanently lose an alert.
Hot → Hot does not duplicate an intent; a later non-Hot → Hot transition can create a new one.
Pending alerts are superseded before delivery when the latest band leaves Hot or seller eligibility
is lost. Their Windows/Telegram text uses asking price, quick-sale range, margin, confidence, and
source URL rather than the legacy numeric rating. Migration 0012 keeps older notification rows.

## Configuration and secrets

`config/default.toml` contains versioned, non-secret defaults and is embedded in installed builds. Fresh mutable state is kept under `%LOCALAPPDATA%\Cookie Fresh` (existing `%LOCALAPPDATA%\AI Laptop Hunter` roots are reused in place for upgrade compatibility): database in `data\`, backups in `backups\`, logs in `logs\`, and optional overrides in `config\local.toml`. Use `config/local.example.toml` as the override template. Partial overrides are merged with defaults and unknown keys are rejected, preventing misspelled settings from being silently ignored. Telegram credentials must be stored through the OS credential vault, not in TOML, SQLite, or logs.

On the first run after this storage change, the application looks only in known legacy locations for `data\ai_laptop_hunter.sqlite3`. If the new per-user database does not yet exist, it creates a transactionally consistent copy, verifies SQLite integrity and migration compatibility, and only then publishes it in `%LOCALAPPDATA%`. The source database is retained unchanged. An existing destination is never overwritten by automatic migration.

`resources/knowledge_base.json` is a versioned, read-only developer-curated catalogue.
Every record requires at least one secure authoritative source URL. The initial catalogue
contains the three known Lenovo IdeaPad S340-14IIL, Acer Swift 3 SF314-54, and Dell
Latitude 7420 model families. The legacy exact-model file does not assign market liquidity.
The v1 hardware catalog and deal policy are separate validated and packaged runtime resources.
The catalog supports CPU/GPU normalization. Stage 2 implements same-city evidence-weighted market
pricing, Stage 3 consumes the validated policy in a pure deterministic deal evaluator, and Stage 4A
persists versioned batches and uses deal bands for Hot/Potential rather than numeric ratings.
Manual labels are reserved for later preference calibration.

## Quality gates

```powershell
ruff check .
mypy src tests
pytest
python scripts/check_utf8.py
python scripts/check_wheel.py dist
```

The quality workflow includes these checks, offscreen desktop construction and a wheel build.
Automatic development-branch Actions are disabled; a manual release gate requires separate authorization. `pytest` resolves `src/`
through project configuration, so it does not require a manually configured `PYTHONPATH`.

See [the architecture decision record](docs/architecture.md) and [the delivery plan](TODO.md).

## Windows development build

Install Node.js 22 with npm plus the packaging extra, then create a verified `onedir`
archive:

```powershell
cd extension\chrome
npm ci
cd ..\..
.\.venv\Scripts\python.exe -m pip install -e ".[ocr,package]"
.\scripts\build_windows.ps1
```

The script downloads or verifies the two pinned PP-OCRv6 model sets, rebuilds and includes
the unpacked Manifest V3 extension under `chrome-extension`, and packages PaddleOCR plus the
trained detection and recognition files. It validates the executable, configuration, seed
data, knowledge base, SQLite migrations, extension manifest, and embedded OCR models, then
runs the packaged application with isolated `%LOCALAPPDATA%`. It verifies legacy import,
database integrity, real OCR inference, and confirms that the source database was not modified before creating
`artifacts\cookie-fresh-windows-x64.zip` plus its SHA-256 file. This remains an
unsigned development artifact. GitHub Actions builds the same artifact on Windows and
retains it for 14 days. The personal-use release intentionally remains unsigned; a trusted
certificate is required only before a future public release.

For personal non-commercial distribution, install Inno Setup 6 and build the per-user installer after the Windows distribution:

```powershell
.\scripts\build_installer.ps1
```

The installer writes fresh program binaries under `%LOCALAPPDATA%\Programs\Cookie Fresh` without requesting administrator privileges. The unchanged Inno AppId `{5E32976D-A559-4B32-89EF-D5235C6B36D7}` reuses the previous installation directory on upgrade, including its legacy name. Upgrade replaces installed binaries and removes the superseded old executable/shortcuts within that installation. Uninstall retains both current and legacy runtime data, backups, logs and configuration. The development installer remains unsigned until a trusted code-signing certificate is configured.

The build creates `artifacts\cookie-fresh-setup-0.2.2-windows-x64.exe` and a matching SHA-256 file. It includes OCR, its two trained model sets, and the stable-ID Chrome extension, and runs an isolated lifecycle check covering installation, packaged startup, database migration, an in-place upgrade and second startup, stale-binary cleanup, uninstall, and user-data retention throughout the upgrade and uninstall.

Installation, pairing, repair, emergency-disable, backup, and uninstall procedures are in
[the operations guide](docs/OPERATIONS.md). Release-scale SQLite acceptance can be repeated
with `python scripts/load_test_sqlite.py`; it defaults to 100,000 synthetic listings and
verifies rollback after a forced process interruption.

## Deal-intelligence v1 status

The validated runtime knowledge assets are `resources/deal_policy.v1.json` and
`resources/hardware_catalog.v1.json`. Stage 1 provides CPU/GPU normalization and extraction.
Stage 2 persists summary-market evidence and implements same-city comparables/quick-sale ranges.
Stage 3 is implemented and CI-accepted as a pure deterministic evaluator for reserves, all-in cost,
margin range, liquidity/confidence, hard rejects, batch scarcity, and explainable
Hot/Potential/Ordinary/Bad bands. The accepted corrective commit is
`47538936e27a0d4862bb9f1619aa10cfb885d929`.

Stage 4A stores append-only/versioned deal evaluations with policy/catalog content SHA-256 and
reads Hot/Potential from the latest persisted batch. Stage 4B implements current-snapshot,
rule-aware condition assertions, persisted seller-risk provenance, and recoverable Hot-transition
notifications through migration 0012. Stages 5–9 are accepted/closed: protocol 2.0,
deterministic Stage 6 pre-ranking, 8+2 selection and city rotation are implemented within
the existing envelope. Manual offline personalization remains optional and off by default.
Cookie Fresh candidate installed/live acceptance remains a separate release gate. The complete logical audit is in
[docs/LOGIC_AUDIT_2026-09-28.md](docs/LOGIC_AUDIT_2026-09-28.md).
