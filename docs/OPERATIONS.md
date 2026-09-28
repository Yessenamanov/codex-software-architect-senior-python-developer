# AI Laptop Hunter operations guide

## Install or upgrade

1. Verify the `.sha256` file beside the ZIP or installer before running it.
2. Prefer the per-user installer. It does not require administrator rights and installs to
   `%LOCALAPPDATA%\Programs\AI Laptop Hunter`.
3. Install a newer version over the same directory. The stable installer identity replaces
   program files while retaining `%LOCALAPPDATA%\AI Laptop Hunter`.
4. Start the desktop application once and open **Диагностика**. Resolve any database,
   migration, disk-space, or packaged-file error before collection is enabled.

The release remains unsigned until a trusted code-signing certificate and release channel
are selected. Windows may therefore show an unknown-publisher warning for development
artifacts.

## Install and pair the Chrome extension

1. Create a dedicated Google Chrome profile for AI Laptop Hunter.
2. On the desktop **Сбор OLX** screen, press **Открыть расширения Chrome** and enable
   **Developer mode**.
3. Press **Открыть папку расширения**, choose **Load unpacked** in Chrome, and select the
   folder that the application opened.
4. The packaged manifest keeps the allow-listed ID stable; no ID needs to be copied.
5. In the desktop **Сбор OLX** screen, copy the pairing code and enter it in the extension
   popup. Treat this code as a secret.
6. Complete the visible manual run, restart-recovery check, and bounded live soak before
   scheduled collection is enabled.

After any application/installer upgrade that replaces the packaged unpacked extension, press
**Reload** for **AI Laptop Hunter Collector** on `chrome://extensions` before the next live run.
Chrome can keep an older service worker alive even when files on disk were replaced. Pair again
only if the private pairing state was removed.

Before live acceptance, press **Проверить автоматику без OLX** on the same screen. The check
uses a disposable database and sanitized messages for 102 cycles, verifies that unchanged
pages do not create duplicate history, verifies one price change, and runs SQLite integrity
and foreign-key checks. It does not open Chrome, contact OLX, or alter the user's data.

When OLX replies in writing, open **Сбор OLX**, enter the ticket/reference and the exact
approved maximum cards per run, minimum delay, and source-data retention period. Press
**Включить автоматизацию**, confirm that the values match the response, close the application,
and open it again. Do not guess a value that OLX did not state. To stop collection, press
**Выключить автоматизацию**; the current run is paused immediately and collection remains off
after restart. The approved retention rule stays enabled for evidence already collected.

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
6. Test tray Exit once during a run and once after Pause. AI Laptop Hunter must disappear from
   Task Manager and leave no owned helper process. Start it again and run Diagnostics to confirm
   SQLite integrity and recovery of any safely released analysis job.

## Backup and repair

Press **Создать копию сейчас** before upgrades or repair. The application verifies the copy,
shows its exact path, and writes `README.txt` beside it. Runtime data is stored under
`%LOCALAPPDATA%\AI Laptop Hunter`; pairing tokens are stored separately and are not part of
GitHub source or database backups.

For a program-file repair, close the application, reinstall the same or newer version to the
same directory, reload the unpacked extension, then run **Диагностика**. Do not delete or
replace the runtime-data directory. Restore a database only through the desktop restore flow,
which accepts a file from any folder, checks integrity and migration compatibility, and
creates a safety copy before replacement.

## Uninstall

Use Windows **Installed apps** to uninstall AI Laptop Hunter. The uninstaller removes the
executable, packaged extension, and shortcuts. It deliberately retains
`%LOCALAPPDATA%\AI Laptop Hunter`, including the database, backups, logs, and local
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
4. Confirm the authorized access method, request limit, retention policy, cities, currency,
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

First action: open `chrome://extensions` and press **Reload** on AI Laptop Hunter Collector,
then retry. This fixed the observed incident because Chrome had retained an older service worker.
If the same error persists, verify that Chrome loaded the exact folder opened by the installed
application before reinstalling or changing desktop validation.

Protocol 2.0 must make this class of failure explicit by rejecting stale contract/build
capabilities at handshake.
