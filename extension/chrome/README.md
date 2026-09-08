# AI Laptop Hunter Chrome Collector

This private Manifest V3 extension is the browser side of AI Laptop Hunter. Stage A
implements the authenticated local connection. Stage B adds passive, command-driven OLX
search/detail extraction backed by sanitized fixtures captured from current OLX.kz pages.
Stage C adds bounded, sequential controlled tabs, a summary deduplication handshake,
transactional detail ingestion, progress, cancellation, navigation timeouts, retry backoff,
and immediate circuit breaking for access denial, CAPTCHA, login walls, identity mismatch,
and broad selector drift. Stage D restores the local connection after Chrome or Hunter
restarts. Stage B/C windowed-Chrome acceptance and a two-cycle restart check passed on
2026-09-07; the longer Stage D soak remains gated on an approved OLX request limit.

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
Chrome for Testing profile. Collection still must not be enabled until the external access
and rate-limit gates are recorded.

## Load in Chrome

1. Open `chrome://extensions`.
2. Enable **Developer mode**.
3. In AI Laptop Hunter, open **«Сбор OLX»** and press **«Открыть папку расширения»**.
4. Choose **Load unpacked** and select that folder. The manifest public key keeps the same
   extension ID (`khfkkndegceoimingfldmaiheakgdhcc`) on each computer, so no allow-list
   editing is required.
5. Press **«Скопировать код сопряжения»** and paste it into the extension popup once.

The desktop collector is disabled by default until its OLX operating gate is approved. Pairing
tokens and built output must not be committed.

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
code in the extension popup. Chrome then shows each controlled tab. The run stops on typed
blocking-page errors, closes its current tab on failure or cancellation, and prints its final
state. The normal application configuration remains unchanged and the collector remains
disabled after the diagnostic exits.
