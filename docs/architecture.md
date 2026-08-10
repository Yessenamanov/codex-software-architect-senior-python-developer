# Architecture Decision Record — Foundation

## Chosen architecture

The application will use a modular monolith with Clean Architecture boundaries:

```text
PySide6 presentation → application use cases → domain
                         ↓                    ↑
                 infrastructure adapters ─────┘
```

The UI never talks to SQLite, Playwright, PaddleOCR, or Telegram directly. Use cases depend on ports; infrastructure provides adapters. This keeps the OLX adapter replaceable and lets parser/OCR/rating logic be tested with fixtures.

## Technology decisions

| Concern | Decision | Reason |
| --- | --- | --- |
| Desktop UI | PySide6 | Native-quality Windows desktop UI, tray support, background tasks, maintained Qt binding. |
| Persistence | SQLite in WAL mode, SQLAlchemy 2 + Alembic | Local-only requirement, transactional integrity, forward migrations. |
| Browser integration | Playwright adapter | Required by the SRS; isolated so the site contract is verified before implementation. |
| OCR | PaddleOCR adapter | Required by the SRS; runs only after original images are obtained. |
| Secrets | OS credential vault (`keyring`) | Telegram token and chat ID must not be in config, database dumps, or logs. |
| Background work | One orchestrated search run; bounded worker pool | Keeps UI responsive and ensures SQLite writes remain serialized/short. |

## Lifecycle and reliability model

`discovered → fetched → extracted → analyzed → scored → notification_decided → completed`

Each stage records a durable outcome. Failed individual advertisements remain retriable and do not abort a search run. A cancellation request stops intake, lets in-flight units finish at a transaction boundary, then releases resources.

## Database design

`advertisements` is the mutable current projection keyed by the verified OLX listing ID. Immutable evidence/history is append-only: `listing_snapshots`, `price_history`, `analysis_runs`, and `notifications`. This resolves a contradiction in the SRS: a single current advertisement record is retained while price/text/photo changes must be auditable and ratings recalculated.

Core tables for the first migration:

- `advertisements`: current OLX state, listing identity, status, latest score/confidence.
- `listing_snapshots`: raw retrieval metadata, source timestamp, content hash, and normalized payload version.
- `price_history`: old/new amount, currency, observed timestamp, change percentage.
- `analysis_runs`: versioned extraction/rating result plus explanations and confidence.
- `notifications`: idempotency key, channel, delivery status and timestamps.
- `deals`, `settings`, `knowledge_cache`, `application_logs`, `schema_version`.

Required indexes: listing ID (primary key), normalized model, CPU, city, score, last observed timestamp, price-history listing/time, and notification idempotency key. Images and OCR intermediates are not stored in SQLite by default; only retained evidence explicitly required for explainability may be stored under an application-controlled cache with retention policy.

## Explicitly deferred until verified

No OLX endpoint, URL, DOM selector, payload shape, browser login flow, image strategy, or rate limit is implemented. These are external contracts and must be captured from permitted, real pages and checked against OLX terms before the adapter is built.
