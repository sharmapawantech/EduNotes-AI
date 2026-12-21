"""Application Layer — Phase 2.7C.

This package is the HTTP-facing surface of the backend: FastAPI
routers, request/response schemas' wiring, dependency injection,
middleware, startup/shutdown, and error handling. It performs no
business logic itself — every route handler orchestrates exactly one
call chain::

    Routes -> Dependency Provider -> ServiceManager -> Business Services
        -> Gateways -> Repositories -> Providers

No route imports a Gateway, Repository, Provider, or Storage module
directly; only :mod:`app.services` (via :mod:`app.api.dependencies`).
"""

from __future__ import annotations
