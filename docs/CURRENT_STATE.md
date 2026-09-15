# Current state — 2026-09-15

This file is the authoritative continuation snapshot for the final Windows release work. Historical handoff files remain useful as chronology, but this document supersedes their old branch, CI, packaging, and release-candidate status.

## Release candidate

The final audit branch is `audit/final-release-2026-09-15`.

The last code commit before this documentation-only synchronization is:

`b9b380b9699bab22a050860b9fc86c63325afd21`

CI run `34923355679` completed successfully on that exact commit. The following gates all passed:

- Windows / Python 3.12: pytest, Ruff, strict mypy, wheel build, and packaged runtime asset verification.
- Chrome extension / Node 22: type-check, build, and tests.
- Package Windows application: fresh PyInstaller distribution, distribution validation, packaged build identity execution, packaged application smoke, packaged OCR smoke, installer lifecycle verification, and unsigned verification artifact upload.

The earlier package failure was not a stale-manifest or PyInstaller-data failure. `build_manifest.json` was present and distribution validation passed. The failing boundary was PowerShell invoking a windowed PyInstaller executable and checking the identity file without a reliable GUI-process completion boundary. `scripts/build_windows.ps1` now launches the packaged executable with `Start-Process -Wait -PassThru`, checks its real exit code, then validates the machine-readable build-info file. The runtime identity gate remains strict: `app_version`, full `git_sha`, and `short_git_sha` must match the build manifest and exact Git HEAD.

## Runtime and packaging identity

`packaging/ai_laptop_hunter.spec` embeds `build/build_manifest.json` as `ai_laptop_hunter/_bundled/build_manifest.json`. Runtime identity is read by `ai_laptop_hunter.build_info`. The packaged desktop handles `--build-info <output-path>` before settings loading and before `QApplication` creation, writes JSON to the requested file, and exits without entering the GUI event loop.

The Windows build and packaged smoke test both execute the frozen application itself and verify:

- `app_version` equals the application version;
- `git_sha` is the exact 40-character Git HEAD used for the build;
- `short_git_sha` equals the first 12 characters of that full SHA.

Static distribution checks remain separate and do not substitute for executing the packaged binary.

## Current application state

The desktop application, Chrome Manifest V3 companion extension, durable SQLite ingestion/analysis pipeline, seller filtering, notification runtimes, backup/restore, diagnostics, rating feedback, OCR subprocess isolation, and Windows packaging paths are implemented and covered by the release gates above.

OCR remains isolated from the desktop process through the production subprocess contract. Pause, stop, cancellation, and lifecycle tests use the runtime test seam without reverting or bypassing the OCR subprocess architecture.

Offline automation uses the generic-N completion protocol: completion messages carry `processed_count`, `target_count`, and a semantically valid exhaustion reason (`target_reached` or `results_exhausted`). UI offline progress is derived from that shared protocol path rather than a test-only UI workaround.

Distribution identity validation aggregates independent full-SHA and short-SHA errors while retaining stale-distribution protection.

## External-policy state

Automated OLX collection remains disabled by default until the user records written OLX approval and the approved operating limits. This is an external operating-policy gate, not a failing software release gate. The relevant policy documents remain `OLX_OPERATING_POLICY.md` and `OLX_APPROVAL_REQUEST.md`.

## Final release sequence

Do not treat the branch artifact as the final release. The required sequence is:

1. Commit this documentation synchronization and obtain a completed/success CI run on the exact documentation HEAD.
2. Merge the final branch into `main` and record the exact resulting main SHA.
3. Wait for CI on that exact main SHA to complete successfully, including the Windows package job.
4. Only then run the final `release-windows` / package workflow against that exact main SHA.
5. Retrieve the real installer artifact and verify its installed/packaged build identity against the exact main SHA.
6. Record the installer filename, byte size, SHA-256, embedded full Git SHA, CI run ID, release workflow run ID, and artifact/release location.

No release should be declared from an intermediate branch run or from an artifact whose embedded Git SHA differs from the final `main` SHA.
