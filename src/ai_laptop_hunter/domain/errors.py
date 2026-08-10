"""Typed failures used across architectural boundaries."""


class ApplicationError(Exception):
    """Base class for expected, user-safe application failures."""


class ConfigurationError(ApplicationError):
    """Raised when application configuration is unavailable or invalid."""


class PersistenceError(ApplicationError):
    """Raised when a transaction cannot be completed safely."""


class ExternalServiceError(ApplicationError):
    """Raised when an external integration cannot provide a valid result."""


class SourceContractError(ExternalServiceError):
    """Raised when a verified source page no longer matches its extraction contract."""
