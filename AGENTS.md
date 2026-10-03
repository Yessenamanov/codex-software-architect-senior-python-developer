# Cookie Fresh — continuation instructions

These instructions are for any Codex session continuing the project, especially on a clean Windows computer.

## Read first

1. Read `PROJECT_CONTEXT.md` first. It is the canonical owner decisions, current product truth,
   accepted source/release state, and next outcome. `docs/CURRENT_STATE.md` is secondary
   continuation evidence and may lag behind `PROJECT_CONTEXT.md`.
2. Before changing collector, deal evaluation, notifications, ratings, or personalization,
   read only the relevant supporting documents for that boundary. Do not bulk-read every
   historical handoff/spec merely as ritual.
3. `docs/SRS.md` is a preserved historical baseline. Current code and the explicit current
   sections of `PROJECT_CONTEXT.md` supersede stale Playwright/parser/rating details.
4. Inspect `git status`, recent commits, and relevant existing diffs before editing.
   Preserve unrelated user changes. Do not run the full test suite as a preflight ritual.

## Non-negotiable project rules

- Act as the implementation executor. The owner/Main/CTO defines product goals, product choices,
  architecture direction, task boundaries, and release authorization. Make routine safe reversible
  implementation decisions independently inside those boundaries.
- Diagnose root causes before changing code. Reproduce/inspect, fix, verify, and check likely
  regressions. Do not hide failures by weakening validation or replacing a real integration with a stub.
- Treat this as a long-lived local Windows product: reliability, explainability, data preservation,
  and low false-positive rates come before feature count.
- Do not invent OLX APIs, response fields, HTML, selectors, seller identifiers, routes, or permissions.
  Preserve verified RU/KZ fixtures and fail-closed source contracts. Current collector scope is
  verified OLX `Частные / Жеке`, not mixed `Все объявления`.
- For verified-private current deal economics, automatic seller commercial score/type/risk heuristics
  are not a downgrade/rejection signal. Explicit manual whitelist/blacklist remains a separate owner
  control; preserve its accepted precedence and history.
- Never commit runtime databases, backups, logs, credentials, local configuration, build output,
  personal seller/deal data, or private diagnostic copies. `.gitignore` is a guardrail, not permission.
- Preserve historical data through additive migrations/provenance. Do not delete or mass-rewrite
  history to implement filtering or compatibility.
- Use the existing architecture and migration system. Add dependencies only when the implemented
  feature materially requires them.
- Commit/push/merge/release only when the current task explicitly authorizes it. Implementation or
  local verification alone is not publication permission.
- Treat collector protocol semantics as versioned API surface. Breaking wire/schema/semantic changes
  require an explicit version/contract bump and stale-client rejection.
- Do not infer a sale, time-to-sale, or liquidity from disappearance under bounded marketplace coverage.
- Do not automatically pool prices across cities. Current comparables are same canonical city.
- Do not use the three historical seed deals as live market comparables unless a record has sufficient
  hardware, city, and actual sale-time evidence. They remain calibration evidence.
- Hardware/defect parsing must be boundary/context aware: no bare numeric GPU aliases, raw substring
  hard rejects, or hard defect from a negated phrase.
- `resources/deal_policy.v1.json` and `resources/hardware_catalog.v1.json` are validated runtime inputs.
  Preserve strict loaders, package/build checks, tests, and exact historical content identity when changed.
- During implementation prefer focused tests/lint/type checks. Use a broad/full local gate once near
  release-critical handoff when justified; do not use repeated full-suite runs as a debugging loop.
  After a test-only/fixture-only corrective, rerun focused affected tests unless production/shared
  integration behavior changed enough to invalidate the prior broad gate.

## Development tool routing

- Use available browser tooling for bounded current OLX contract verification. Once a volatile contract
  is verified, capture it in deterministic fixtures/tests instead of repeatedly browsing it.
- Installed Windows+Chrome acceptance must use the packaged application/extension; an in-app browser
  observation is source-contract evidence, not installed acceptance.
- Graphify is optional navigation/impact-analysis tooling, not a prerequisite. Use it only when it
  materially reduces uncertainty; verify conclusions against source/tests/runtime.
- Sub-agents may be used when genuinely separable work or independent high-risk review justifies their
  additional usage cost. Keep overall WIP=1 and do not accept sub-agent reports as proof without checking.

## Restore and development on a clean computer

The next continuation may happen on a different Windows computer. Do not assume paths, local Git state,
installed extension state, SQLite contents, or credentials from the previous work PC exist.

For development, follow `docs/FRESH_WINDOWS_HANDOFF.md`. The repository contains source, tests,
migrations, configuration defaults, seed examples, and documentation. Personal runtime state is restored
separately from a private SQLite backup; it must never be fetched from GitHub.

After cloning, the supported bootstrap command is:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\bootstrap_development.ps1 -WithPackaging
```

Run the source application with:

```powershell
.\.venv\Scripts\python.exe -m ai_laptop_hunter.presentation.main
```

For ordinary application installation on a clean machine, use only the installer produced by a verified
release gate for the exact accepted product-source SHA. Do not treat a docs-only branch commit as a new
application build.

Mutable runtime data belongs under `%LOCALAPPDATA%\Cookie Fresh`.
Existing `%LOCALAPPDATA%\AI Laptop Hunter` data is reused in place for upgrade compatibility.
`ai_laptop_hunter` remains the internal Python namespace, not the product name.

## Known business facts

- Lenovo IdeaPad S340: asking 100,000 KZT, bought 50,000 KZT, sold 83,000 KZT, confirmed profit 33,000 KZT, ROI 66%.
- Acer Swift 3 SF314-54: asking 35,000 KZT, bought 15,000 KZT, repair/upgrade 20,000 KZT, sold 52,000 KZT, confirmed all-in cost 35,000 KZT, profit 17,000 KZT, ROI about 48.57%.
- Dell Latitude 7420: asking 170,000 KZT, initially bought 137,000 KZT, 30,000 KZT refunded after BIOS-password discovery, effective purchase cost 107,000 KZT; resale for 120,000 KZT confirmed by the user on 2026-09-05. Profit before unreported additional costs: 13,000 KZT. Actual sale date is unknown.

These are calibration seeds and historical evidence, not permanent market-price norms. Do not overfit scoring or negotiation estimates to three examples.

## Current OLX collection direction

Accepted product source for Cookie Fresh 0.2.3 is commit
`4168d8a0f598a63fbba086d0c2e2d9e4e57309af`
(parent `51fcb501081c3e112cb85fb57d05df73ff9741eb`) on
`fix/live-chrome-pairing-2026-09-15`.

Current atomic identities:
- desktop: `0.2.3`;
- Chrome extension/client: `0.2.4`;
- protocol: `2.1`;
- collector contract: `summary-detail-plan-v2`;
- build: `cookie-fresh-collector-0.2.4-plan-v2`;
- parser: `olx.kz-2026-10-03.1`.

Current collector contract:
- search only verified OLX `Частные / Жеке`;
- prove both `search[private_business]=private` and exact selected-state controls on every page;
- support verified RU/KZ OLX renderings and canonical KZ/RU listing URLs;
- canonical supported city keys/routes are:
  `ekibastuz/ekibastuz`, `pavlodar/pavlodar`, `aksu/aksu_5689`,
  `astana/astana`, `almaty/alma-ata`;
- aliases Алматы / Алма-Ата / Алмата are one canonical city;
- unsupported cities fail before navigation; do not invent slugs or nationwide fallback;
- each run scans fresh page 1, then bounded durable per-city backfill with overlap/dedupe;
- user target is 10–100 successfully persisted NEW/CHANGED qualified results;
- normal inter-detail delay default is 3s, retries use separate 5s/10s backoff;
- valid removed/bounded-unavailable details may be skipped without terminating the ordered plan;
- partial time-budget completion preserves accepted work and continuation state;
- legacy mixed market summaries remain `legacy_unverified`; only proved private pages create
  `private_verified` current evidence;
- automated seller commercial heuristics do not block/demote verified-private economics/Hot;
  explicit manual seller controls remain separate;
- standalone Персонализация and Оценка сделки are hidden; Мои оценки remains;
- exact immutable human-rating binding is preserved and stale writes fail transactionally;
- Telegram notifies durable transitions into Выгодное/Hot with frozen evaluation economics.

The final Windows release workflow for the accepted product source completed successfully:
run `37122216720`, exact head
`4168d8a0f598a63fbba086d0c2e2d9e4e57309af`.
Published prerelease tag:
`windows-test-4168d8a0f598a63fbba086d0c2e2d9e4e57309af`.
Installer:
`cookie-fresh-setup-0.2.3-windows-x64.exe`;
SHA-256:
`4fe94ac39e5fed8e68cac8b383d13366ac39d23cc96910b387b2e7d7cf5f1560`.
This proves the remote release gate/build/lifecycle smoke, not installed live behavior.
Installed 0.2.3 Windows+Chrome/private OLX acceptance remains pending until explicitly verified.

The transient console flashes are a deferred known issue. ProcMon evidence tied them to the
Paddle/PaddleOCR child checks `where nvcc` and `where ccache`; do not modify subprocess behavior
unless a later task explicitly authorizes that corrective.
