# AI Laptop Hunter

Local Windows application that monitors OLX laptop listings and highlights listings that may be undervalued. The program supports human decisions; it never purchases or contacts sellers automatically.

## Status

Foundation stage: repository, architecture, configuration, logging, error taxonomy, versioned SQLite schema migrations, and a manually invoked OLX.kz browser adapter are in place. OCR, UI, scoring, notifications, scheduler, and business logic are deliberately not implemented yet.

## Prerequisites

- Windows 10/11
- Python 3.12 or 3.13
- Git

## Setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
pytest
```

Optional integrations are installed only when their adapters are implemented:

```powershell
python -m pip install -e ".[olx,ocr,notifications,dev]"
playwright install
```

The OLX adapter is disabled by default. Set `olx.enabled` only after recording the approved request limits and operational scope; the first MVP must use manual runs, not a background scheduler.

## Configuration and secrets

`config/default.toml` contains versioned, non-secret defaults. Local overrides belong in ignored `config/local.toml`; it must be explicitly merged by a future configuration use case. Telegram credentials must be stored through the OS credential vault, not in TOML, SQLite, or logs.

`resources/knowledge_base.json` is a versioned, read-only developer-curated catalogue. It is intentionally empty until each initial record is checked against an authoritative specification source.

## Quality gates

```powershell
ruff check .
mypy src tests
pytest
```

See [the architecture decision record](docs/architecture.md) and [the delivery plan](TODO.md).
