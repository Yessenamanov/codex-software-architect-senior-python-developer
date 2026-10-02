# OLX operating policy

> Historical record. The approval/reference prerequisite below was superseded by the
> owner's 2026-10-02 product decision. Current collection requires the packaged Chrome
> extension and authenticated pairing, with the existing sequential limits. No OLX
> response, reference, or date is required. See `PROJECT_CONTEXT.md` and `OPERATIONS.md`.

Status: **official Help Center request accepted 2026-09-08; written response pending;
automated collection disabled**.

## What “approved mode” means

AI Laptop Hunter may enable automatic OLX collection only after OLX confirms in writing all
of the following for this specific application:

1. the allowed access method for monitoring public third-party laptop listings;
2. the maximum request/navigation rate and retry behavior;
3. the allowed pages and fields;
4. the retention and deletion rules for source text, URLs, photos, and derived history;
5. whether a dedicated OLX account, Developer Portal application, or identifying client is
   required.

The official OLX API limit is not a browser-collection allowance. OLX documents a maximum of
4,500 API calls per five minutes, but the same FAQ says the API cannot read other people's
advertisements and can manage only advertisements belonging to the authorized account. The
Chrome extension therefore remains a proposed integration until OLX approves it. `robots.txt`
is also not treated as permission.

Official references:

- <https://developer.olx.kz/kz/articles/faq>
- <https://developer.olx.kz/articles/getting-access-to-api>
- <https://developer.olx.kz/doc/regulations.kk.pdf?v49=>

## Proposed v1 access envelope

These values are conservative technical ceilings submitted for OLX review. They do not grant
permission and cannot close the external gate.

- One scheduled run every 15 minutes.
- One laptop-category search page per run.
- At most 10 new or changed detail pages per run.
- At least 10 seconds between page navigations.
- At most three attempts for a navigation timeout; no retry for access denial, CAPTCHA, login
  walls, invalid content, or selector drift.
- One dedicated, visible Google Chrome profile on one user's Windows computer.
- Public search pages, public listing detail pages, and listing images served from the observed
  OLX CDN only.
- Stop the run immediately on HTTP 403/429, access denial, CAPTCHA, or a login wall. Never
  bypass CAPTCHA, rotate proxies, conceal automation, contact sellers, or automate an account.
- Do not collect phone numbers, messages, cookies, credentials, or unrelated tab data.

At the proposed maximum this is 11 normal page navigations per run and 44 per hour. Timeout
retries count against the same 11-attempt provisional budget and reduce the number of detail
pages collected in that run. Replace this provisional ceiling with OLX's written limit before
scheduled collection is enabled.

The submitted envelope has **one search/category page per run**. Current software can represent
multiple configured cities, but that configuration must not be interpreted as permission to open
one search page for every city in the same run. Until written approval explicitly permits a larger
search-page budget, a future multi-city scheduler must rotate one selected city/search per run.
Summary-first ranking may improve which detail pages are opened but must stay inside the same
navigation ceiling.

## Product decisions for v1

- Marketplace and currency: OLX Kazakhstan and KZT only. A listing without an explicit KZT
  price remains price-unknown.
- Geography: Ekibastuz by default. Pavlodar+Aksu, Astana, and Almaty are optional user-enabled
  markets. Market-price comparables remain same-city in v1; enabling another city does not
  automatically pool its prices with Ekibastuz.
- Time: persist machine timestamps in UTC and display them in the Windows local time zone.
- Notifications: Windows tray notifications and optional Telegram notifications. Telegram
  secrets belong in Windows Credential Manager through `keyring`; recovery means re-entering
  or revoking the bot token, never displaying or exporting it.
- Raw page HTML and browser storage are never retained.
- Downloaded photos are temporary and are deleted after OCR, including safe cleanup after an
  interrupted process.
- Proposed source-evidence retention, subject to OLX approval: retain listing title,
  description, source URL, and photo URLs for 90 days after last observation; then erase those
  fields from historical snapshots while retaining content hashes, normalized hardware facts,
  price history, timestamps, and the user's own deal records. Any future summary-market table
  containing source title/URL/location follows the same approved source-evidence retention
  boundary. No seller contact data is stored.

The configurable redaction job is implemented and tested but disabled. Automatic collection
must not be enabled until OLX confirms the retention period and that exact value is recorded
and enabled in the local configuration.

## Deal/rating acceptance policy

The deterministic bootstrap deal policy is allowed to operate with zero manual labels once its
implementation tests and live acceptance pass. It must remain explainable and must not invent
hardware, market price, sale status or condition.

Manual labels are for later personalization/calibration:
- roughly 50 varied high-quality labels may justify an **experimental** offline comparison;
- approximately 300 current varied labels remains the preferred robust evaluation target;
- no fixed five-city requirement exists, because the owner may intentionally operate only in
  Ekibastuz. Evaluation must represent the actually enabled geography and deal classes;
- learned policy evaluation must use an untouched split by listing identity and time, not random
  observation rows;
- system-generated labels never become training truth.

For any learned policy, retain the conservative quality goals:
- “Hot” precision target at least 90 percent;
- “Hot or potential” combined precision target at least 80 percent;
- report recall and false-positive rate rather than optimizing precision alone;
- no surfaced recommendation may rely on a hardware fact without source evidence.

These are learned-policy acceptance targets, not a requirement to hide deterministic bootstrap
results until 300 labels exist.

## Approval record required before enablement

Store the OLX response date, responder, approved method, exact limits, permitted fields,
retention terms, and any account/client-identification requirements in this document. Then
configure the approved limiter and retention period, run the Stage D soak, and only afterward set
the collector flags in the user's local configuration.
