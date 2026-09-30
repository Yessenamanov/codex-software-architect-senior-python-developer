# AI Laptop Hunter — continuation instructions

These instructions are for any Codex session continuing the project, especially on a clean Windows computer.

## Read first

1. Read `docs/CURRENT_STATE.md` first; it is the authoritative continuation snapshot.
2. Read `README.md`, `TODO.md`, `CHANGELOG.md`, `docs/architecture.md`,
   `docs/LOGIC_AUDIT_2026-09-28.md`, `docs/DEAL_RANKING_ALGORITHM_V1_DRAFT.md`,
   `docs/HUNTER_KNOWLEDGE_V1_EXPANDED_DRAFT.md`, and
   `docs/RATING_TRAINING_HANDOFF.md` before changing deal/collector code.
3. Read `docs/SRS.md` as the preserved historical baseline; its Playwright/parser/rating details
   are superseded where current documents explicitly say so.
4. Inspect `git status`, recent commits, and the full test suite. Preserve unrelated user changes.

## Non-negotiable project rules

- Work as the project's long-term technical owner. The user defines product goals and
  product choices; make routine architecture, implementation, testing, security, and
  operational decisions independently and carry each approved stage to a working result.
- Diagnose root causes before changing code. Reproduce, inspect, fix, test, and check for
  regressions; do not hide failures by weakening validation or replacing a real integration
  with a stub.
- Treat this as a long-lived local Windows product: reliability, explainability, data preservation, and low false-positive rates come before feature count.
- Do not invent OLX APIs, response fields, HTML, selectors, seller identifiers, or permissions. Keep automated collection disabled until access and real fixtures are verified.
- Do not use commercial/blacklisted seller listings in OCR, deep analysis, Price Intelligence, Negotiation Intelligence, Deal Scoring, or notifications. Manual whitelist overrides manual blacklist, which overrides automatic classification.
- Never commit runtime databases, backups, logs, credentials, local configuration, build output, or personal seller/deal data. `.gitignore` is a guardrail, not permission to expose data.
- Preserve historical data through migrations and eligibility flags; do not delete it to implement filtering.
- Use the existing architecture and migration system. Add dependencies only when the implemented feature requires them.
- Use a separate, understandable commit for each completed stage and run relevant quality gates first.
- Treat collector protocol semantics as versioned API surface. Any breaking schema or semantic
  change requires a protocol-version bump and explicit stale-client rejection; never repeat the
  mixed-version `1.0` failure.
- Do not infer a sale, time-to-sale, or liquidity from disappearance under bounded newest-first
  search coverage. Store last-seen evidence only until an explicit revalidation/coverage contract
  exists.
- Do not automatically pool prices across cities. v1 comparables are same-city; optional cities
  are separate user-enabled markets.
- Do not use the three historical seed deals as live market comparables unless that record has
  sufficient hardware, city, and actual sale-time metadata. They remain calibration evidence.
- Hardware/defect parsing must be boundary/context aware: no bare numeric GPU aliases, no raw
  substring hard rejects, and no defect hard reject from a negated phrase.
- `resources/deal_policy.v1.json` and `resources/hardware_catalog.v1.json` are validated runtime
  inputs as of Stage 1. Preserve strict loaders, package/build checks and tests whenever they
  change. A schema version alone is not enough to identify historical evaluation semantics:
  Stage 4 persistence must also record exact policy/catalog content identity (for example SHA-256).

## Development tool routing

- Use the Codex Browser/Chrome integration for real-page capture and browser validation.
  Use Windows Computer Use for native desktop applications, not as the primary browser
  controller.
- If Chrome integration is unavailable, diagnose the ChatGPT browser extension and Native
  Messaging Host first. Do not invent page contracts or silently substitute unverified
  selectors, fixtures, or another browser profile.

## Restore and development on a clean computer

Follow `docs/FRESH_WINDOWS_HANDOFF.md`. The repository is sufficient for source, tests, migrations, configuration defaults, seed examples, and documentation. Personal runtime state is restored separately from a private SQLite backup; it must never be fetched from a public repository.

After cloning, the supported bootstrap command is:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\bootstrap_development.ps1 -WithPackaging
```

Run the app with:

```powershell
.\.venv\Scripts\python.exe -m ai_laptop_hunter.presentation.main
```

Mutable runtime data belongs under `%LOCALAPPDATA%\AI Laptop Hunter`, not inside the repository.

## Known business facts

- Lenovo IdeaPad S340: asking 100,000 KZT, bought 50,000 KZT, sold 83,000 KZT, confirmed profit 33,000 KZT, ROI 66%.
- Acer Swift 3 SF314-54: asking 35,000 KZT, bought 15,000 KZT, repair/upgrade 20,000 KZT, sold 52,000 KZT, confirmed all-in cost 35,000 KZT, profit 17,000 KZT, ROI about 48.57%.
- Dell Latitude 7420: asking 170,000 KZT, initially bought 137,000 KZT, 30,000 KZT refunded after BIOS-password discovery, effective purchase cost 107,000 KZT; resale for 120,000 KZT confirmed by the user on 2026-09-05. Profit before unreported additional costs: 13,000 KZT. Actual sale date is unknown.

These are calibration seeds and historical evidence, not permanent market-price norms. Do not overfit scoring or negotiation estimates to three examples.

## Current OLX collection direction

The dedicated Google Chrome Manifest V3 extension, authenticated loopback, bounded collector,
restart recovery, offline acceptance, OCR handoff, and self-service OLX approval switch are
implemented. Read `docs/CHROME_EXTENSION_SPEC.md` and `docs/RATING_TRAINING_HANDOFF.md` before
changing them. Repository defaults remain disabled until the user records OLX's written access, rate, scope,
and retention terms and the final bounded live soak passes. Do not infer the user's private local
enablement state from source defaults. Rating feedback is stored but does not retrain the policy
automatically. Deal-intelligence Stages 1–4B are implemented: Stage 3 remains a pure evaluator,
Stage 4A persists append-only batches and reads Hot/Potential from the latest deal band, and
Stage 4B adds current-snapshot structured condition evidence, persisted seller risk, and
recoverable Hot-transition notifications. Stage 4 is complete. Stage 5 collector protocol 2.0
implements summary collection, a desktop ordered detail plan, and strict stale-extension rejection;
visible Windows+Chrome v2 acceptance remains pending. Stage 5 source is complete after corrective;
Stage 6 Hunter pre-ranking starts only after Stage 5 acceptance. Bootstrap deal intelligence works
independently of labels. Do not fabricate page fields,
seller identities, permissions, access behavior, model quality, or approved limits.
