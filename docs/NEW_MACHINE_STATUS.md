# Continuation on the replacement computer — 2026-09-05

> Historical record. Current product identity is Cookie Fresh. PROJECT_CONTEXT.md
> supersedes this document; the OLX approval/reference gate was removed on 2026-10-02.

The source was recovered through the authenticated GitHub connector from commit
`5e590ed2fa456258262032b7cd00a73d577b018a`, including all 129 tracked files.
The original recent commits were inspected through that connector.

This directory is a **local recovery snapshot**, not a clone of the original Git
history. Its initial commit records the source snapshot and its following commits
record local development. No remote is configured. Do not push this independent
history over GitHub. Once Desktop cloning works, apply the exported continuation
patch to a normal clone of the source commit, then review and commit there.

Git command-line authentication could not access the private repository. GitHub
Desktop lists the repository, but Windows capture/input failed with an unsupported
interface. No credentials were extracted or changed.

The `.venv` uses Python 3.12.14 from the bundled local runtime. Base, development,
PyInstaller, OCR, and Telegram dependencies are installed. This environment depends on
that local Python runtime remaining available; use the standard bootstrap if it is removed.
Google Chrome and Inno Setup 6.7.3 are installed. Telegram application support is packaged,
but the user's bot token and chat connection are intentionally not configured in source control.

The launcher in the task's `outputs` directory sets LOCALAPPDATA for the launched
process to the project's ignored `data/local-appdata` directory. This isolates the
application's SQLite data, logs, and backups from the borrowed computer's normal
profile. The launcher does not modify the system environment.

The user's private backup is no longer available, so the former runtime database cannot be
restored. A fresh database is empty until the user explicitly imports the three preserved
historical examples. Any other listings, settings, and deal history from the old computer
must be treated as unavailable rather than reconstructed from guesses.
Dell's confirmed sale is 120,000 KZT, purchase after refund 107,000 KZT. Confirmation
date is 2026-09-05; the actual sale date and any additional expenses are unknown.

The three preserved deals have now been imported into the isolated local database. Continue
the TODO plan. Scheduled OLX collection remains disabled pending the recorded integration
prerequisites.

Update 2026-09-05: the user selected a dedicated Google Chrome extension for autonomous
OLX collection. The implementation contract is `docs/CHROME_EXTENSION_SPEC.md`. The isolated
local database now contains the three preserved seed deals, including the confirmed Dell
sale for 120,000 KZT. A verified SQLite backup was created after import; runtime backups stay
private and must not be committed to GitHub.

Update 2026-09-07: GitHub Desktop now has a normal clone at
`C:\Users\Mi Gaming\Documents\GitHub\codex-software-architect-senior-python-developer`.
Commit `99ec790` is confirmed on `origin/main`; its complete tree matches the prepared Stage
C/D and CI work. Stage C controlled collection and Stage D scheduling/health implementation
are therefore preserved remotely.
The collector remains disabled by default. Automated and simulated transport tests pass, but
live acceptance is still blocked because Codex computer use exposes only its in-app browser,
not the installed Google Chrome profile. Complete the dedicated-profile visible run,
restart-recovery check, and bounded live soak before enabling autonomous collection.

Stage E update 2026-09-07: the release-scale SQLite acceptance passed with 100,000 listings,
forced process interruption, replay deduplication, price changes, integrity, and foreign-key
checks. Windows packaging now rebuilds and includes the Chrome extension. A packaged-startup
failure exposed an incompatible ICU DLL inherited from the build machine's ambient PATH;
the PyInstaller specification now limits native discovery to Windows and the active Python
environment, and the rebuilt packaged startup passes.

OCR update 2026-09-07: PaddlePaddle 3.3.0 CPU and PaddleOCR 3.7.0 were installed in the
project environment and their PP-OCRv6 detection/recognition models were downloaded to the
ignored private project cache. PaddlePaddle's CPU self-check passed. A real generated laptop
specification image was recognized with all expected CPU, RAM, and SSD tokens. Windows CPU
oneDNN failed on the current model contract, so the adapter now selects the documented
non-oneDNN path and accepts PaddleOCR 3.7's nested JSON result format.

Analysis-worker update 2026-09-08: each new immutable listing snapshot now creates a durable
SQLite analysis job. The event-driven worker uses its own connection, recovers interrupted
jobs, rechecks seller eligibility, retries failures with configured bounds, deletes temporary
photos after OCR, and persists one idempotent versioned analysis result. It remains disabled
with the OLX gate until the approved operating limits and packaged OCR runtime are ready.

Backup update 2026-09-08: backup creation is explicitly manual. The two-button screen creates
and verifies a copy, displays its exact path, writes a nearby `README.txt` for a new computer,
and restores a selected file from any folder only after verification and an automatic safety copy.

UI update 2026-09-07: collector search/detail/ingestion progress and explicit cancellation
are visible in the desktop screen. The crowded Seller, Deals, and Backup action groups now
use responsive multi-row layouts; all twelve tabs were rendered and checked at 800x600.

Knowledge-base update 2026-09-07: the three preserved Lenovo, Acer, and Dell model families
are curated from official manufacturer documents. Schema version 2 requires at least one
secure source URL per record. Liquidity remains unknown until labelled market evidence is
available.

Collector safety update 2026-09-07: the Chrome run controller now enforces the requested
maximum number of detail pages. Search summaries beyond the cap are still counted and
deduplicated, but Chrome does not open their detail pages during that run. Cancellation now
interrupts a configured inter-page wait immediately instead of waiting for its timer.

Chrome acceptance update 2026-09-07: official Chrome for Testing 152.0.7977.82 was used with
an isolated profile because current branded Google Chrome ignores command-line unpacked
extension loading. The first live run exposed a missing content-script message receiver:
the classic loader could not reliably import the module graph. The build now bundles that
graph into one directly injected classic script and exposes no parser file as a web-accessible
resource. Two bounded windowed OLX runs passed with a full Chrome and desktop-loopback
restart between them. The isolated database retained one advertisement, one snapshot, no
false price-history event, valid foreign keys, and `integrity_check=ok`. Scheduled collection
remains disabled until OLX access, rate, retention, and a longer bounded-soak gate are recorded.

Release update 2026-09-08: Inno Setup 6.7.3 compiled the production installer and an isolated
smoke-test installer. The full lifecycle test installed the application, started the installed
executable, imported and migrated a legacy database, verified the Windows Telegram credential
vault, uninstalled the application, and confirmed that user data remained. The portable ZIP and
installer both have generated SHA-256 sidecars in `artifacts/`. Telegram setup was subsequently
completed through the in-application **Настройки** screen and its test message was received. Autonomous
OLX scheduling remains disabled while the actual Help Center response and approved operating
limits are pending.

Packaging repair 2026-09-09: the failed clean GitHub packaging run was traced to Paddle's
official model archives using an `_infer` top-level directory while the preparation script
looked for the final installed directory name. The script now discovers the directory from
the required model files and accepts it only when every pinned SHA-256 matches. A clean
official-model download, 174 Python tests, Ruff, strict mypy, extension type-check/build/22
tests, packaged startup, real packaged OCR inference, and the complete Inno Setup lifecycle
all pass locally. The resulting unsigned installer is about 269 MB; most of its size is the
requested offline Paddle runtime and the two trained model sets. The local artifacts have
matching SHA-256 sidecars. This repair remains local until an explicit GitHub backup request.

Desktop UX update 2026-09-09: the source now uses the selected hybrid design with dark left
navigation, a light workspace, responsive overview cards, consistent modern controls, a
bundled Cyrillic-capable Inter font, and a dedicated laptop-search icon for the application,
executable, installer, and shortcuts. All twelve screens and the 800x600 layout were rendered
successfully from an isolated database. The user confirmed receipt of the Telegram test
notification on the target computer. The personal-use release will remain unsigned; signing
is deferred unless the application is later distributed publicly. The executable and installer
were rebuilt on 2026-09-10 with these UX changes and the disabled-by-default OLX approval switch.

Waiting-period polish update 2026-09-09: the source now has fifteen user-facing screens. A
new-computer checklist verifies Chrome, the packaged extension, Telegram, a valid backup, and
collector pairing; rating feedback is stored as append-only four-class decisions with reasons
and progress toward 300 examples; and a privacy screen previews the configurable audited
redaction of expired OLX source evidence. Retention and scheduled collection remain disabled
until OLX confirms the exact rules. The full source test suite passes; no executable, installer,
commit, or GitHub backup was produced during this local stage.

Offline automation update 2026-09-10: **Сбор OLX** now includes a cancellable safe acceptance
action. It completes 102 protocol/ingestion cycles in a disposable database, proves that 100
unchanged observations create no duplicate evidence, records one verified price change, and
checks SQLite integrity and foreign keys. It performs no network request and leaves the live
OLX and installer gates unchanged.

Self-service enablement update 2026-09-10: **Сбор OLX** now records a written-response
reference and the approved cards-per-run, inter-page delay, and source-retention period. A
confirmed button atomically enables the collector, analysis worker, and retention enforcement
for the next launch. Disabling pauses current work immediately and persists collection-off;
the approved retention rule remains active for already collected source evidence.

Final local verification 2026-09-11: the interrupted Inno Setup build had completed successfully.
The production ZIP and unsigned installer were found with matching SHA-256 sidecars. The isolated
installer lifecycle was extended and rerun to prove clean installation, first startup, legacy-data
import and all nine migrations, packaged OCR inference, in-place upgrade, second startup,
stale-runtime cleanup, uninstall, and preservation of the same SQLite user-data marker through
both upgrade and uninstall. The complete suite passed with 188 Python tests, Ruff, strict mypy,
UTF-8 and compilation checks, a verified wheel, extension type-check/build, and 22 extension tests.
The verified build was then installed over the older local copy, started against the real
per-user database, and migrated it from eight to nine versions. SQLite integrity, foreign keys,
and every pre-existing row projected onto the old schema matched the pre-update safety copy.
The desktop shortcut and packaged Chrome extension remain present, and the current production
installer plus its SHA-256 sidecar were copied to the desktop for offline use.

Handoff update 2026-09-11: rating feedback is durable training evidence but does not currently
retrain the rating policy. The user wants a self-service export and eventually guarded local
recalibration that can operate when Codex is unavailable. The complete requirements, data-safety
rules, evaluation gates, OLX activation steps, transfer procedure, and the observed dark collector
scroll-area regression are recorded in `docs/RATING_TRAINING_HANDOFF.md`. Treat that document as
required reading on a replacement computer.

Update 2026-09-28: the current continuation branch is
`fix/live-chrome-pairing-2026-09-15`. The installed Windows test build based on
`b1bfc319febd1d4db89131245f16afe1b9010fc1` completed a real collection after the unpacked
Chrome extension was explicitly reloaded. Before reload, Chrome was executing an older cached
service worker; its old progress semantics caused the current desktop to raise
`Collector progress target changed during the run` and cancel without dropping pairing.
This exposed a protocol-version discipline defect, not a WebSocket failure. Protocol 2.0 must
negotiate a build/capability contract and reject stale extensions before starting a run.

Product direction was also updated: Hunter should become useful at zero manual labels through a
versioned hardware catalog, same-city market evidence, conservative quick-sale/margin ranges and
summary-first pre-ranking. Manual Hot/Potential/Ordinary/Bad labels remain later personalization
evidence; ~300 varied labels is a robust evaluation target rather than a prerequisite for
bootstrap usefulness. Disappearance is not treated as sale/liquidity evidence, current seed deals
remain calibration-only until their metadata is sufficient for live comparables, and optional
cities remain separate markets. See `CURRENT_STATE.md`, `LOGIC_AUDIT_2026-09-28.md`,
`DEAL_RANKING_ALGORITHM_V1_DRAFT.md`, and `COOKIE_FRESH_KNOWLEDGE_V1_EXPANDED_DRAFT.md`.
