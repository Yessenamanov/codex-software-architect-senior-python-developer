# Rating training and continuation handoff

## Current product state on 2026-09-11

The tested feature commit is `74832da` (`feat: complete offline-ready desktop release`). The
Windows application, OCR models, Chrome extension, Telegram delivery, manual backup/restore,
first-run checklist, privacy retention workflow, and the disabled-by-default OLX enable switch
are implemented. The installed database was migrated from eight to nine migrations without
changing any pre-existing row. The production installer is intentionally ignored by Git and is
stored locally on the desktop; personal databases, backups, configuration, and credentials must
never be committed.

The remaining product gates are OLX's written response, the exact approved access/rate/scope and
retention values, a bounded live soak under those limits, and rating calibration from varied real
labels. The collector must stay disabled until the user records the written-response reference
and approved values in **Сбор OLX**.

The collector screen currently has a visual regression in the installed light theme: the
scrollable content background is dark while some text remains dark, making labels difficult to
read. Fix the `QScrollArea`/viewport/background styling, render the complete screen at 800x600 and
the user's normal resolution, rerun UI tests, then rebuild the executable and installer. Do not
change collector behavior while fixing this presentation defect.

## What the application does automatically

After authorized collection is enabled and the app is restarted, the program can collect a
bounded set of listings through the paired Chrome extension, deduplicate observations, retain
price history, gate known commercial or blacklisted sellers, download allowed OLX CDN photos,
run local OCR, persist structured evidence, calculate results supported by the current policy,
and deliver only eligible notifications that meet the configured threshold. It does not buy,
contact sellers, or expose Telegram credentials.

This is useful filtering before any training. The user does not need to label every collected
listing. Search settings, seller eligibility, evidence validation, rating bands, and the
notification threshold reduce what needs attention. Insufficient evidence must remain unknown;
never invent a score merely to fill a screen.

## What “Обучение рейтинга” does today

The screen records append-only human decisions for eligible listings using four labels:
`hot`, `potential`, `ordinary`, and `bad`. Each decision includes a reason category and optional
notes. A newer decision becomes the current label while older decisions remain available for
audit. Progress is measured toward a representative target of 300 currently labelled listings.

The application does **not** currently retrain or alter its rating policy from these labels. It
automatically accumulates market observations and price history, which improves the available
comparison evidence, but weights and thresholds remain versioned engineering decisions. This
separation prevents a wrong prediction from teaching the next generation of predictions.

The user can label a manageable mixed sample, for example 10–20 listings per review session,
rather than processing every listing. Include examples from every rating band, different price
ranges, brands, conditions, cities, commercial and private sellers, good deals, and convincing
false positives. Fifty to one hundred high-quality labels may support an initial calibration;
approximately 300 varied current labels are the target for a more reliable evaluation. These are
quality milestones, not permission to overfit or claim accuracy without held-out results.

## Next self-service training work

The user wants training to remain possible when Codex is unavailable. Implement this in safe,
reviewable stages:

1. Add one button, **Создать пакет для обучения**, to the rating-training screen. Export a
   versioned UTF-8 JSON dataset plus a human-readable CSV, `README.txt`, and SHA-256 manifest.
   Include sanitized listing features, evidence availability, score breakdown, latest human
   label, reason, and timestamps. Exclude Telegram data, pairing tokens, contacts, raw private
   configuration, local paths, and unnecessary seller identifiers. Show the exact output path,
   verification result, and current labelled count in the UI.
2. Build a deterministic offline calibration command that consumes only the versioned export.
   Split by listing identity and time into training and untouched validation data. Report class
   coverage, confusion matrix, precision/recall for `hot` and `potential`, false-positive rate,
   and comparison with the active policy. A random row split that leaks repeated observations of
   one listing is invalid.
3. Store an accepted policy as validated, human-readable JSON with schema version, training-data
   fingerprint, metrics, creation time, and model/policy version. Never load pickle or executable
   model files. Add a guarded in-app import, compatibility validation, preview, explicit
   activation, retained previous version, and one-click rollback.
4. Only then consider local automatic recalibration. It must be opt-in, require minimum class and
   time coverage, train only from human labels, evaluate against untouched holdout data, reject a
   candidate that does not beat the active policy by predefined acceptance rules, run first in
   shadow mode, keep an audit log, and roll back automatically on degraded observed quality.
   Never let model-generated labels train the same model.

Until these stages exist, describe the feature accurately: the app stores training feedback for
later calibration; it does not learn by itself.

## OLX self-service enablement

On **Сбор OLX**, the user must enter:

- the OLX ticket/reference and response date;
- the approved maximum detail pages/cards per run;
- the approved minimum pause between page navigations;
- the approved source-evidence retention period.

If OLX gives exact limits, use them. If the response only says “reasonable frequency” and omits
retention, do not represent the displayed defaults as OLX-approved facts; retain the response and
seek clarification where needed. The enable action atomically turns on the OLX collector, Chrome
companion, analysis worker, and approved retention enforcement for the next launch. The disable
action pauses current work and persists collection-off, while an already approved retention rule
continues protecting previously collected source evidence.

After enablement, run a small visible collection first, verify Chrome pairing, SQLite integrity,
deduplication, OCR cleanup, notification volume, circuit-breaker behavior, and then perform the
bounded Stage D soak. Do not weaken CAPTCHA, access-denial, login-wall, retry-budget, origin, image,
or seller-safety checks to make acceptance pass.

## Moving to another computer

Install the unsigned x64 Windows installer, install Google Chrome, load the packaged extension
through the first-run screen, pair it once, configure Telegram again through Windows Credential
Manager, and restore a verified application backup if historical data is needed. The `.sha256`
file is optional verification metadata and is not installed. Windows may cache an older shortcut
icon; the canonical icon is `resources/icons/app_icon.ico` and both the built executable and
installer use it.

Read `AGENTS.md`, `docs/NEW_MACHINE_STATUS.md`, `docs/OPERATIONS.md`,
`docs/CHROME_EXTENSION_SPEC.md`, and this document before continuing development.
