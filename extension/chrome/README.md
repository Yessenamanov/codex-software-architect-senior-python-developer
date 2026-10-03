# Cookie Fresh Collector

Current extension/client version: **0.2.3**; build identity
`cookie-fresh-collector-0.2.3-plan-v1`; protocol **2.0**, contract
`summary-detail-plan-v1`. Manifest key, permissions, pairing model and stable extension
ID are preserved. Reload after upgrade; the desktop rejects the previous packaged worker.

This private Manifest V3 extension is the browser side of Cookie Fresh. Stage A
implements the authenticated local connection. Stage B adds passive, command-driven OLX
search/detail extraction backed by sanitized fixtures captured from current OLX.kz pages.
Stage C adds bounded, sequential controlled tabs, a summary deduplication handshake,
transactional detail ingestion, progress, cancellation, navigation timeouts, retry backoff,
and immediate circuit breaking for access denial, CAPTCHA, login walls, identity mismatch,
and broad selector drift. Stage D restores the local connection after Chrome or Cookie Fresh
restarts. Stage B/C windowed-Chrome acceptance and a two-cycle restart check passed on
2026-09-07; later installed/live acceptance is separate from offline source checks.

## Development build

Install Node.js with npm, then run:

```powershell
cd extension\chrome
npm install
npm run typecheck
npm run build
npm test
```

The unpacked extension is produced in `extension/chrome/dist`. The build uses esbuild to
bundle the typed extractor and message listener into one classic content script. Chrome
injects that bundle directly; parser code is not exposed as a web-accessible resource.

The fixture contract is versioned in `src/olx_extractor.ts`. Fixtures contain only the DOM
fields used by the parser; seller identity, contacts, real listing IDs, real image URLs,
advertising, cookies, and unrelated page content are removed before commit.

The 2026-09-07 fixtures were observed in a user-visible Chromium session. The built content
script was then accepted against current OLX search and detail pages in a dedicated windowed
Chrome for Testing profile. The accepted owner decision removed the OLX approval/reference gate. Collection remains
bounded to one search page, ten detail cards, one inactive controlled tab and the configured delay.

## Load in Chrome

1. Open `chrome://extensions`.
2. Enable **Developer mode**.
3. In Cookie Fresh, open **«Сбор OLX»** and press **«Открыть папку расширения»**.
4. Choose **Load unpacked** and select that folder. The manifest public key keeps the same
   extension ID (`khfkkndegceoimingfldmaiheakgdhcc`) on each computer, so no allow-list
   editing is required.
5. Press **«Скопировать код сопряжения»** and paste it into the extension popup once.

Fresh desktop defaults enable collection after loading/reloading and authenticated pairing.
Existing explicit disable settings remain respected. Pairing tokens and built output must not be committed.

## Manual Stage C diagnostic

Install the collector and development dependencies, build the extension, and load `dist` in
the dedicated Chrome profile. Then run one bounded diagnostic from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe scripts\manual_chrome_collector.py `
  --extension-id khfkkndegceoimingfldmaiheakgdhcc `
  --search "notebooks=https://www.olx.kz/elektronika/noutbuki-i-aksesuary/noutbuki/"
```

The command prints the local one-time pairing code and waits up to two minutes. Enter that
code in the extension popup. Chrome opens the controlled tab in the background. The run stops on typed
blocking-page errors, closes its current tab on failure or cancellation, and prints its final
state. The normal application configuration remains unchanged after the diagnostic exits.
