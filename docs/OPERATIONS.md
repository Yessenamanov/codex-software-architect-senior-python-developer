# Cookie Fresh operations guide

Candidate identity: desktop 0.2.2; Cookie Fresh Collector 0.2.3, build
`cookie-fresh-collector-0.2.3-plan-v1`; protocol 2.0 / summary-detail-plan-v1.
This guide describes operations after a separately authorized release; the current source
corrective does not authorize a build, release workflow or live OLX run.

## Install or upgrade

1. Verify the `.sha256` file beside the ZIP or installer before running it.
2. Prefer the per-user installer. It does not require administrator rights and installs to
   `%LOCALAPPDATA%\Programs\Cookie Fresh`.
3. Install a newer version over the same directory. The stable installer identity replaces
   program files while retaining the existing data root. An upgrade can keep the legacy
   installation and data paths; do not move or delete them for cosmetic reasons.
4. Start the desktop application once and open **Диагностика**. Resolve any database,
   migration, disk-space, or packaged-file error before collection is enabled.

The release remains unsigned until a trusted code-signing certificate and release channel
are selected. Windows may therefore show an unknown-publisher warning for development
artifacts.

## Install and pair the Chrome extension

1. Create a dedicated Google Chrome profile for Cookie Fresh.
2. On the desktop **Сбор OLX** screen, press **Открыть расширения Chrome** and enable
   **Developer mode**.
3. Press **Открыть папку расширения**, choose **Load unpacked** in Chrome, and select the
   folder that the application opened.
4. The packaged manifest keeps the allow-listed ID stable; no ID needs to be copied.
5. In the desktop **Сбор OLX** screen, copy the pairing code and enter it in the extension
   popup. Treat this code as a secret.
6. Check the desktop connection status, then use **Проверить сейчас** for a bounded run.

After any application/installer upgrade that replaces the packaged unpacked extension, press
**Reload** for **Cookie Fresh Collector** on `chrome://extensions` before the next live run.
Chrome can keep an older service worker alive even when files on disk were replaced. Pair again
only if the private pairing state was removed.

Before live acceptance, press **Проверить автоматику без OLX** on the same screen. The check
uses a disposable database and sanitized messages for 102 cycles, verifies that unchanged
pages do not create duplicate history, verifies one price change, and runs SQLite integrity
and foreign-key checks. It does not open Chrome, contact OLX, or alter the user's data.

Fresh installations enable the bounded collector by default. Load/reload the packaged
extension and pair it with the desktop app; no OLX approval number, date, or response
reference is required. Existing explicit collection-disable settings remain respected.
Use **Включить автоматизацию** to restore collection after a local disable and restart
after changing its limits. **Выключить автоматизацию** stops new collection and keeps it
off after restart. Existing enabled source retention stays enabled.

## Emergency disable

Use **Приостановить** on **Сбор OLX** first. If the desktop cannot be opened, disable the
extension on `chrome://extensions`. Both actions stop new collection without deleting the
database. Keep the collector disabled when a CAPTCHA, access-denied page, login wall, or
selector-contract error is shown; resolve the condition in the visible dedicated profile
before resuming.

## Live stability acceptance

1. Start the application while idle and note its CPU use in Task Manager.
2. Start collection and switch repeatedly between Overview, Hot, Potential, Listings, Price
   history, Deals, Settings, and OLX collection; navigation must remain responsive.
3. Press Pause, record the count, and wait up to two minutes. At most the current safe image
   operation may finish; the count must then stay fixed and CPU use must fall substantially.
4. Press Resume and confirm processing continues without duplicate listings.
5. Test Cancel both while running and while paused; the collector must return to idle and stop
   CPU-heavy work.
6. Test tray Exit once during a run and once after Pause. Cookie Fresh must disappear from
   Task Manager and leave no owned helper process. Start it again and run Diagnostics to confirm
   SQLite integrity and recovery of any safely released analysis job.

## Backup and repair

Press **Создать копию сейчас** before upgrades or repair. The application verifies the copy,
shows its exact path, and writes `README.txt` beside it. Runtime data is stored under
`%LOCALAPPDATA%\Cookie Fresh` for a fresh install, or the reused
`%LOCALAPPDATA%\AI Laptop Hunter` root for an upgrade. Pairing tokens are stored separately and are not part of
GitHub source or database backups.

For a program-file repair, close the application, reinstall the same or newer version to the
same directory, reload the unpacked extension, then run **Диагностика**. Do not delete or
replace the runtime-data directory. Restore a database only through the desktop restore flow,
which accepts a file from any folder, checks integrity and migration compatibility, and
creates a safety copy before replacement.

## Uninstall

Use Windows **Installed apps** to uninstall Cookie Fresh. The uninstaller removes the
executable, packaged extension, and shortcuts. It deliberately retains
the chosen product-data root (Cookie Fresh or its legacy upgrade path), including the database, backups, logs, and local
configuration. Disable or remove the unpacked extension from Chrome separately.

Delete retained data only after making any required backup and confirming that the history
is no longer needed.

## Release acceptance

Before distributing a release:

1. Run the complete Python, Ruff, mypy, UTF-8, extension type-check/build/test, wheel, Windows
   distribution, and installer lifecycle checks. The installer check must include clean install,
   first startup and migration, packaged OCR, in-place upgrade, second startup, uninstall, and
   preservation of the same isolated user data across upgrade and uninstall.
2. Run `python scripts/load_test_sqlite.py` at its default 100,000-listing scale.
3. Confirm the dedicated-profile manual run, Chrome and desktop restart recovery, and a
   bounded live soak against the approved source contract.
4. Confirm the configured bounded collection limits, retention policy, cities, currency,
   timezone, active deal-policy/catalog versions, and notification thresholds. A learned policy
   additionally requires its documented holdout dataset/metrics; the bootstrap policy does not
   require 300 labels.
5. Verify that source, artifacts, logs, and backups contain no pairing token, browser secret,
   cookie, credential, or unrelated personal data.
6. Sign the executable and installer when the release certificate and channel are available.

## Mixed desktop/extension version symptom

Known live symptom from 2026-09-19:
- first OLX search page opens;
- desktop immediately reports cancellation around 0/target;
- application log contains `Collector progress target changed during the run`;
- WebSocket/pairing may remain connected.

First action: open `chrome://extensions` and press **Reload** on Cookie Fresh Collector,
then retry. This fixed the observed incident because Chrome had retained an older service worker.
If the same error persists, verify that Chrome loaded the exact folder opened by the installed
application before reinstalling or changing desktop validation.

Protocol 2.0 must make this class of failure explicit by rejecting stale contract/build
capabilities at handshake.
