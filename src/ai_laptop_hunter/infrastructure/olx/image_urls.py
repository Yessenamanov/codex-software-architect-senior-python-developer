"""Verified OLX image-origin boundary shared by collection and OCR infrastructure."""

from urllib.parse import urlparse

OLX_IMAGE_HOST = "apollo.olxcdn.com"


def validated_olx_photo_url(value: str) -> str:
    """Return a photo URL only when it uses the observed OLX HTTPS image CDN."""
    parsed = urlparse(value)
    hostname = parsed.hostname
    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError("photo URL has an invalid port") from error
    if (
        parsed.scheme != "https"
        or hostname is None
        or not (hostname == OLX_IMAGE_HOST or hostname.endswith(f".{OLX_IMAGE_HOST}"))
        or parsed.username
        or parsed.password
        or port is not None
        or not parsed.path.startswith("/")
    ):
        raise ValueError("photo URL must use the approved OLX image CDN")
    return value
