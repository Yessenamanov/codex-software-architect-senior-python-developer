# Changelog

All notable changes are documented here.

## [0.1.0] - 2026-08-11

### Added

- Initial repository, package boundaries, and Python quality-tool configuration.
- Typed TOML configuration and safe SQLite connection policy.
- Rotating file logging foundation and application error taxonomy.
- Architecture decision record and staged delivery plan.
- Configuration-driven, manually invoked OLX.kz browser adapter based on verified public-page selectors.
- Initial transactional SQLite migration for listings, history, analyses, notifications, deals, settings, cache, and logs.
- Transactional listing repository with content-hash deduplication and append-only price history.

### Changed

- Documented that the official OLX API cannot retrieve third-party listings and is not a valid primary source for the required market monitor.

### Deferred

- All OLX-specific parsing until the real external contract and permissions are verified.
