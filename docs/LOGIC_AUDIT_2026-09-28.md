# Logic and consistency audit — 2026-09-28

Scope: current working branch `fix/live-chrome-pairing-2026-09-15`, the installed live collector
behavior, repository documentation, and the draft Hunter deal-intelligence policy/catalog.

This is a design/consistency audit. It does not claim that the draft deal-intelligence features are
already implemented.

## High-severity findings

### 1. Collector protocol allowed semantically incompatible builds to pair

Observed live symptom: first OLX search page opened, then the desktop cancelled at 0/10 with
`Collector progress target changed during the run`.

Root cause: Chrome was executing an older cached unpacked-extension service worker whose
search-progress semantics differed from the current desktop. Both sides still identified as
protocol `1.0` / client `0.1.0`, so handshake did not reject the mixed generation.

Resolution for the live machine: Reload the unpacked extension on `chrome://extensions`.

Permanent design rule:
- any schema **or semantic** breaking change increments the collector protocol major version;
- protocol 2.0 must advertise an explicit collector-contract/capability or build identifier;
- the desktop rejects incompatible capability/build contracts during hello, before a run starts;
- an installer/program upgrade requires reloading the unpacked extension.

### 2. Global pre-ranking is impossible with the current immediate disposition protocol

Protocol 1.0 returns `needs_detail` after each summary. That necessarily biases collection toward
earlier cards and prevents ranking a whole bounded summary set.

Required design: protocol 2.0 uses two phases:
1. collect/acknowledge summaries;
2. desktop sends an ordered detail plan;
3. extension opens only planned details.

The two-phase change must not increase the external navigation budget.

### 3. Multi-city configuration can exceed the originally submitted one-search-page envelope

The OLX request proposed one category/search page per run. Current runtime can construct one search
per configured city. Therefore enabling multiple cities can multiply search-page navigations even
before detail work.

Until OLX explicitly allows a larger envelope, the safe future multi-city strategy is one
city/search page per run with round-robin rotation. Optional cities are user-selected markets, not
permission to increase pages per run.

### 4. Disappearance cannot currently prove sale or liquidity

Collection is bounded and newest-first. A listing can disappear from the scanned page because it
aged out, ordering changed, filtering changed, or a run was incomplete.

Therefore v1 must not convert absence/disappearance into confirmed sale, time-to-sale,
fast/normal/slow liquidity, or quick-sale price evidence. The database may retain first/last seen.
Disappearance-based liquidity is disabled until a future explicit revalidation/coverage contract
can prove absence.

### 5. The three historical seed deals lack enough metadata for automatic live price samples

The preserved deals are real owner outcomes and useful calibration examples, but current data does
not consistently contain actual sale time, city, and complete comparable hardware. Dell's actual
sale date is explicitly unknown.

A closed-sold deal receives the high confirmed-sale market weight only when the record has city,
actual sold-at time, and sufficient hardware/configuration evidence. Existing seed deals remain
calibration evidence until enriched; they are not silently mixed into current market comparables.

## Medium-severity findings

### 6. Summary-only and detail-confirmed hardware evidence must not have equal weight

OLX titles can omit or misstate configuration. A title-parsed exact model + CPU/GPU can support a
market sample, but with a lower evidence weight than detail/OCR-confirmed hardware. Ambiguous or
partial title parsing is exploration evidence, not a precise comparator.

### 7. Cross-city price pooling would hide real local-market differences

Ekibastuz is the default market. Pavlodar+Aksu, Astana, and Almaty are optional markets. Enabling
more than one city must not automatically combine their price distributions. v1 is same-city only.

### 8. Raw substring aliases can create catastrophic hardware false positives

Bare GPU aliases such as `1650` can collide with prices/model numbers; short family aliases such
as bare `G15` are ambiguous; shorter models can match inside longer ones.

Required normalizer rules:
- no bare numeric GPU aliases;
- token/boundary-aware matching;
- longest/specific alias first;
- short/ambiguous CPU aliases require CPU context;
- ambiguous family aliases require brand/family context;
- duplicate normalized aliases are rejected unless explicitly disambiguated.

### 9. Raw defect substring matching is unsafe

`залит` inside “не залит”, or a repair term inside “ремонт платы не производился”, must not
produce a hard reject. Defect parsing requires positive assertion and local negation/context.

### 10. Static price tables would become stale

Static resources describe hardware/family/risk priors; live prices come from same-city
observations and sufficiently complete user sale records.

### 11. New draft JSON files are not currently packaged runtime assets

That is correct while they are drafts. Activation must update wheel, PyInstaller/installer asset
validation, build checks and tests in the same implementation stage.

### 12. Architecture documentation named SQLAlchemy/Alembic as active persistence

The actual database path is stdlib `sqlite3` plus ordered packaged SQL migrations and a custom
migration runner. SQLAlchemy/Alembic remain dependencies but are not the active mechanism.

## Policy/ranking safeguards retained

- 40k–180k KZT is a soft purchase target, not a hard deal reject.
- 10k KZT baseline preparation reserve remains a versioned owner-policy assumption.
- 8–10k KZT positive expected margin is not Bad by definition.
- old CPU generation is not a reject by itself;
- unknown evidence remains unknown rather than guessed;
- Hot/Potential must expose reasons, margin range, liquidity basis, confidence, and risks;
- self-generated predictions never become human training labels;
- user decisions remain final.

## Remaining validation work

Q20/Q30/Q40, the 45-day recency half-life, evidence weights, and the “fewer than three stronger
alternatives” scarcity rule are deterministic bootstrap heuristics, not validated market facts.
They stay versioned/explainable and may be tuned only against real outcomes without rewriting
historical evaluations.
