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
and PyInstaller dependencies are installed. This environment depends on that local
Python runtime remaining available; use the standard bootstrap if it is removed.
OCR models, Chromium, Telegram, and Inno Setup are not installed or configured.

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
Commit `eae9663` is confirmed on `origin/main`. Stage C controlled collection and Stage D
scheduling/health implementation were completed in a separate writable development clone
and copied with SHA-256 equality checks into the GitHub Desktop clone for review and push.
The collector remains disabled by default. Automated and simulated transport tests pass, but
live acceptance is still blocked because Codex computer use exposes only its in-app browser,
not the installed Google Chrome profile. Complete the dedicated-profile visible run,
restart-recovery check, and bounded live soak before enabling autonomous collection.
