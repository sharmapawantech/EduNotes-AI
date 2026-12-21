"""Version 1 of the HTTP API.

Each module in this package defines one ``APIRouter`` for a single
resource family. :mod:`app.api.router` aggregates every router
defined here under the application's versioned prefix.
"""

from __future__ import annotations
