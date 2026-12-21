"""Configuration package.

The only supported public entry point for reading configuration
anywhere in the application is :func:`get_settings`. Constants (fixed
vocabulary such as enums and folder names) are exposed separately via
``app.config.constants``.

Example:
    >>> from app.config import get_settings
    >>> settings = get_settings()
"""

from app.config.settings import Settings, get_settings

__all__ = ["Settings", "get_settings"]
