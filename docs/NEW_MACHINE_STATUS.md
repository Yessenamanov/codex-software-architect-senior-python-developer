# Continuation on the replacement computer — 2026-09-05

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
installer both have generated SHA-256 sidecars in `artifacts/`. Live Telegram delivery still
requires the user's BotFather token through the in-application **Настройки** screen. Autonomous
OLX scheduling remains disabled while the actual Help Center response and approved operating
limits are pending.
