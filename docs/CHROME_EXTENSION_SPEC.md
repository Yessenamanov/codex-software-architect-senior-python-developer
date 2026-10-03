# Cookie Fresh Collector — technical specification

Status: Stages 5–9 accepted/closed. Current source candidate: Cookie Fresh Collector 0.2.3;
Cookie Fresh installed/live acceptance is pending the separately authorized release gate.
The prior protocol 1.0 collector was live-tested; its stale-worker incident is documented below.
Decision date: 2026-09-05  
Owner: Cookie Fresh
Target: Google Chrome on Windows 10/11, Manifest V3

## 1. Product objective

Build a private Chrome extension that discovers new OLX.kz laptop listings without daily
user input and sends verified observations to the local Cookie Fresh desktop
application. The desktop application remains the system of record and owns persistence,
seller filtering, OCR, analysis, scoring, history, and notifications.

The extension is a replaceable collection adapter. It must not purchase items, contact
sellers, reveal phone numbers, solve CAPTCHA challenges, conceal automation, rotate
proxies, or send browsing data to any remote service operated by this project.

## 2. Definition of done

The collector is complete when a user can configure searches in Cookie Fresh, leave
Chrome and Cookie Fresh running, and receive one durable observation for every newly discovered
eligible OLX listing without opening or pasting URLs manually. Duplicate page visits must
not create duplicate advertisements or notifications. A changed price must create price
history. Collection failures must be visible and recoverable without database corruption.

## 3. System boundary

```text
Cookie Fresh scheduler
        |
        | authenticated loopback protocol
        v
Chrome extension service worker
        |
        +--> controlled OLX search tab --> search content script
        |
        +--> controlled OLX detail tab --> detail content script
        |
        v
versioned observation envelope
        |
        v
desktop ingestion -> seller gate -> images/OCR -> analysis -> score -> notification
```

### 3.1 Extension responsibilities

- Receive enabled search definitions from the desktop application.
- Schedule or accept collection runs while Chrome is running.
- Reuse only a dedicated Chrome profile created for Cookie Fresh.
- Open one controlled search/detail tab at a time by default.
- Extract only fields proven against retained, anonymized fixtures.
- Detect login walls, consent pages, CAPTCHA, HTTP denial, incomplete DOM, and selector
  drift; stop the affected run and report a typed error.
- Submit observations through the local authenticated transport.
- Keep only short-lived operational state needed to finish or resume a run.

### 3.2 Desktop responsibilities

- Own search configuration, interval, city filters, run state, and pause/resume controls.
- Authenticate every extension request and reject unknown protocol versions/origins.
- Validate OLX host, canonical URL, listing ID, value types, and summary/detail identity.
- Deduplicate observations and maintain immutable snapshots and price history.
- Apply Seller Intelligence before image download, OCR, deep analysis, and notifications.
- Own retries that cross browser restarts, health reporting, logs, and local backups.
- Never trust extension payloads merely because they came from localhost.

## 4. Technology and packaging

- Chrome Extension Manifest V3.
- TypeScript with strict type checking; emitted JavaScript contains no remote code.
- Service worker for orchestration and content scripts for DOM extraction.
- Minimal extension popup: connection, last run, pause/resume, and error state only.
- No analytics, advertisements, remote configuration, CDN scripts, or third-party runtime
  dependencies unless reviewed and pinned.
- Development installation uses Chrome `Load unpacked`. A signed/store distribution
  decision is a separate release gate.

The extension source lives under `extension/chrome/`. It has its own lint, type-check, unit
test, fixture test, and deterministic build commands. The built directory is generated and
must not be committed unless the release process explicitly changes that policy.

## 5. Local transport

### 5.1 Chosen design

Use a loopback WebSocket endpoint owned by Cookie Fresh, bound only to
`127.0.0.1` on a configured fixed port. A dynamic port isn't used because a Chrome
extension cannot read the desktop application's private filesystem to discover it. The
desktop creates a random long-lived pairing token in its private
selected runtime directory (`%LOCALAPPDATA%\Cookie Fresh` on fresh installs, or the
existing `%LOCALAPPDATA%\AI Laptop Hunter` root on upgrades). During one-time setup, the user pairs
the extension through the desktop UI; the extension stores the token in
`chrome.storage.local`. The token is never committed, logged, placed in URLs, or stored in
SQLite.

Chrome extension identity is derived from the public `manifest.key` and permanently
allow-listed during the handshake. Every message uses a request ID and protocol version.
Invalid tokens, origins, oversized frames, replayed request IDs, and incompatible versions
are rejected before payload parsing.

Native Messaging remains a fallback if Chrome prevents a reliable loopback connection.
It is not the first implementation because it requires per-machine host registration and
couples installation to the final extension ID.

### 5.2 Message contract

Implemented strict Protocol 2.0 messages:

- `hello` / `hello_ack`: exact client, contract, build, and capability validation.
- `ping` / `pong`: authenticated connection liveness.
- `run_requested`: one search, run ID, deadline, detail budget, timeout, and minimum delay.
- `cancel_run`: desktop cancellation request.
- `run_started`: extension acknowledgement of run start.
- `listing_summary` / `summary_ack`: summary evidence and persistence acknowledgement.
- `summary_phase_complete` / `detail_plan`: summary count and one ordered desktop plan.
- `listing_detail` / `listing_accepted`: planned detail and transactional ingestion acknowledgement.
- `run_progress`: phase and discovery, plan, detail, processed, and budget counters.
- `run_completed`: truthful final counters and exhaustion reason.
- `run_failed`: typed terminal failure.
- `run_cancelled`: terminal cancellation acknowledgement.

Historical/planned concepts `searches_snapshot` and `collector_health` are not implemented
Protocol 2.0 messages. Search configuration travels in `run_requested`.

Current protocol 2.0 parsing is strict: unknown fields are rejected. There is no implicit
minor-version unknown-field compatibility. Missing required fields, invalid types, non-OLX
hosts, and summary/detail ID mismatches reject that observation. Payload and image-size limits
are mandatory.

A breaking schema **or semantic** change requires a protocol-version bump. The 2026-09-19 live
mixed-version incident showed why: a stale cached service worker could still authenticate while
using older progress semantics. Protocol 2.0 requires client version `0.2.3`, contract
`summary-detail-plan-v1`, build `cookie-fresh-collector-0.2.3-plan-v1`, and capabilities
`summary_phase`, `ordered_detail_plan`, `strict_detail_plan`. Incompatibility rejects the hello
before connection and run start; the loaded extension stops reconnecting and asks for reload/update.

## 6. Collection workflow

1. Cookie Fresh starts the loopback endpoint and scheduler.
2. The extension connects and authenticates with the exact current client/build identity.
3. At the requested interval, Cookie Fresh creates a durable run ID.
4. The extension visits one configured search URL in a controlled tab.
5. The search script waits for a proven completion condition, then extracts visible cards.
6. The extension submits every valid unique summary and receives `summary_ack`; desktop persists
   lightweight market evidence before any detail navigation.
7. The extension sends `summary_phase_complete`; desktop returns one ordered `detail_plan`.
   Chrome visits only planned IDs in that order, with no replacements. Desktop accepts only
   the next not-yet-ingested ID; rejected details do not advance the plan or write to SQLite.
   If a planned detail is unavailable after bounded retries, Chrome ends the detail phase with
   the accepted prefix. It reports `results_exhausted` below the aggregate navigation budget;
   `request_budget_exhausted` means the aggregate protective attempt budget was exhausted.
   `planned_count` retains the full issued plan size and `detail_count` counts accepted details.
8. The desktop validates and persists the observation transactionally.
9. Seller gating runs before downloading photos or invoking OCR.
10. The extension closes only tabs it created and reports the final run state.

Only one run may be active. A new schedule tick while a run is active is coalesced into one
future run. Cancellation stops new navigation and allows an in-flight message to reach a
transaction boundary.

## 7. Operating policy

Initial defaults must be conservative and configurable in the desktop application:

- 15-minute minimum interval per search until real measurements justify another value.
- One OLX navigation at a time.
- Bounded detail-page budget per run.
- Cached known-listing fingerprints to avoid unnecessary detail visits.
- Exponential backoff with jitter for transient navigation failures.
- Immediate circuit breaker for CAPTCHA, repeated 403/429 responses, unexpected login
  challenges, or repeated selector-contract failure.
- No automatic retry while the circuit breaker is open. The UI explains the reason and
  requires the user to resolve a browser challenge normally before collection resumes.

These defaults are operational safeguards, not a claim of permission from OLX. The
current fixture-backed collector enables fresh defaults after authenticated pairing and
extension loading. The owner removed the approval/reference gate on 2026-10-02; this does
not change the operational limits or authorize new traffic in this source task.

## 8. Data and privacy

- Collect only fields needed by the existing listing, seller, price, OCR, and scoring
  contracts.
- Do not collect phone numbers, private messages, contacts, unrelated browsing history,
  cookies, passwords, or data from non-OLX tabs.
- Content scripts match only explicit `https://www.olx.kz/` URL patterns.
- Host permissions use the narrowest OLX and loopback scopes supported by Chrome.
- Raw page HTML is not retained in production. Sanitized fixtures remove seller contact
  data, account identifiers, query secrets, and unrelated content before commit.
- Image fields are accepted only from the observed HTTPS OLX CDN
  (`*.apollo.olxcdn.com`) at both the extension and desktop protocol boundaries.
- Images are temporary inputs and follow the existing local deletion/retention policy.
- Logs contain run/listing IDs and typed errors, never tokens, cookies, full HTML, or
  private browser state.

## 9. Failure model

The extension must report stable error codes rather than free-form-only messages:

- `desktop_unavailable`
- `authentication_failed`
- `protocol_incompatible`
- `navigation_timeout`
- `access_denied`
- `captcha_required`
- `login_required`
- `selector_contract_changed`
- `listing_identity_mismatch`
- `payload_rejected`
- `run_cancelled`

One malformed listing does not fail the whole run. Access denial, CAPTCHA, protocol
failure, or broad selector drift stops the run to prevent repeated traffic and bad data.

## 10. Delivery stages and acceptance gates

### Stage A — skeleton and contract

- Create Manifest V3 extension, strict TypeScript build, service worker, popup, and tests.
- Define the versioned message schemas in one language-neutral JSON Schema source.
- Add desktop loopback server behind a disabled feature flag.
- Prove authenticated handshake, reconnect, size limits, and rejection paths locally.

Acceptance: no OLX network access; all contract/security tests pass.

### Stage B — fixture-backed extraction

Implementation and acceptance status: complete on 2026-09-07. The bundled classic content
script extracted current search and detail pages in a dedicated windowed Chrome for Testing
profile after the module-loader design was replaced with a build-time bundle.

- Capture current search/detail pages through a normal user-visible Chrome session.
- Sanitize and approve fixtures before committing them.
- Implement search and detail content scripts only against those fixtures.
- Add selector-change and malformed-page regression tests.

Acceptance: required fields match the existing Python OLX contract; no invented seller
identity or missing evidence is produced.

### Stage C — controlled end-to-end run

Implementation and acceptance status: complete on 2026-09-07. Two bounded windowed runs
used one search and at most one detail page each. The repeated result retained one
advertisement and one content snapshot, created no false price-history event, and passed
SQLite integrity and foreign-key checks.

- Add controlled tab lifecycle, deduplication handshake, progress, cancellation, timeouts,
  backoff, and circuit breaker.
- Connect accepted observations to existing transactional ingestion.
- Demonstrate a manual run against OLX with visible diagnostics.

Acceptance: repeated run creates no duplicates; a price change creates exactly one history
event; interruption leaves SQLite valid.

### Stage D — autonomous scheduling

Implementation status: complete on 2026-09-07 behind the disabled-by-default collection
gates. Chrome and the desktop loopback were both restarted between two successful bounded
runs, proving persisted-pairing recovery. A longer live soak remains an acceptance gate and
must use the request limit approved by OLX.

- Connect the existing desktop scheduler to extension availability and collection runs.
- Add startup/reconnect behavior, pause/resume, latest-success age, and actionable health UI.
- Run a bounded soak test using the dedicated Chrome profile.

Acceptance: automatic runs recover from Chrome/desktop restart, never overlap, stop on
CAPTCHA/access denial, and notify only through the existing durable notification pipeline.

### Stage E — release hardening

- Package extension and desktop companion coherently. **Complete:** the verified Windows
  ZIP and installer now contain the rebuilt unpacked extension under `chrome-extension`.
- Add upgrade compatibility tests for protocol and parser-contract versions. **Complete:**
  Python, TypeScript, and the shared JSON Schema must expose the same version constants;
  uncoordinated protocol or parser upgrades are rejected.
- Load-test 100,000 persisted listings and process interruption recovery. **Complete:** the
  2026-09-07 synthetic acceptance run verified 100,000 current rows, deduplicated replay,
  price history, forced uncommitted-transaction rollback, integrity, and foreign keys.
- Document installation, repair, uninstall, data retention, and emergency disable steps.
  **Complete:** see `docs/OPERATIONS.md`.

Acceptance: Windows release checklist passes; no secrets or runtime data are present in
source, artifacts, or logs.

## 11. Test matrix

- Unit: URL/ID validation, message schemas, state machine, backoff, circuit breaker.
- Fixture: normal listing, negotiable/no price, promoted card, missing field, removed ad,
  changed markup, duplicate card, conflicting summary/detail ID, multiple photo variants.
- Integration: extension-to-loopback authentication, reconnect, replay rejection, payload
  bounds, cancellation, desktop unavailable, Chrome restart.
- End-to-end: discovery, unchanged repeat, price change, seller gate, OCR handoff,
  notification idempotency, graceful shutdown.
- Non-functional: bounded CPU/memory, no overlapping runs, no non-OLX tab access, no token
  leakage, SQLite integrity after forced interruption.

## 12. Scope exclusions for the first release

- Firefox, Edge, Brave, macOS, Linux, and mobile browsers.
- Chrome Web Store publication.
- Cloud collection or synchronization.
- CAPTCHA solving, fingerprint spoofing, proxy rotation, or access-control circumvention.
- Automatic seller contact, phone extraction, messaging, or purchasing.
- Scraping private account pages or unrelated tabs.

## 13. Estimate

With the existing desktop scheduler, ingestion, SQLite history, OCR adapter, rating core,
and UI foundation, Stages A–D are estimated at 8–14 focused engineering days after Chrome
is available for real-page fixture validation. Stage E depends on soak-test findings and
the chosen extension distribution method. This estimate assumes one developer, OLX.kz
only, sequential collection, and no CAPTCHA bypass requirement.

## 13. Implemented protocol 2.0 — summary-first detail planning

Stage 5 source implementation is complete after corrective. A visible Windows+Chrome Protocol 2.0
acceptance run remains; Stage 6 starts only after Stage 5 acceptance.

Within the same configured/authorized navigation envelope:
1. extension visits the permitted search page and submits all valid summaries from that page;
2. desktop acknowledges summaries without opening details immediately;
3. extension sends `summary_phase_complete`;
4. desktop selects eligible new/changed summaries in discovery order, capped by
   `max_detail_pages`, and returns an ordered `detail_plan`;
5. extension opens only planned listing details, sequentially and under the existing detail cap;
6. progress reports phase, summaries discovered, details planned, details received, details
   processed, and the fixed configured detail budget. UI completed/total always means processed
   details/detail budget. Completion reports all counts and exhaustion reason.

Stage 6 will add deterministic Cookie Fresh pre-ranking and, for a detail target of 10, 8 exploitation
+ 2 exploration slots.
If fewer eligible candidates exist, unused slots remain unused; the extension must not create
extra navigation merely to fill a quota.

Compatibility requirements:
- `PROTOCOL_VERSION = "2.0"` on both sides;
- explicit contract/build identity and all required capabilities in hello;
- strict stale-client rejection before `run_requested`;
- no semantic reuse of 1.0 message names/fields when their meaning changed;
- upgrade tests include cached/stale extension simulation.

External policy requirement:
the submitted provisional request allows one search/category page per run. Multiple configured
cities must therefore not multiply search-page navigations until written authorization allows it;
Stage 5 chooses the first configured city/search; Stage 6 owns rotation within this envelope.
