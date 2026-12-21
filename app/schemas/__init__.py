"""Pydantic v2 request/response schemas for the Application Layer.

This package defines the HTTP-facing data shapes the Routes layer
(:mod:`app.api`) accepts and returns. It contains no business logic —
every schema here maps to (and is populated from) a Business Service
Layer dataclass or ORM model returned by :mod:`app.services`.
"""

from __future__ import annotations
