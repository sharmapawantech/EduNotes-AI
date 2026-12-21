"""Stage 7 fixtures: re-use the Stage 6 PostgreSQL fixtures (single definition, no copy)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

if "study_support" in sys.modules:
    study_support = sys.modules["study_support"]
else:
    _path = Path(__file__).resolve().parents[1] / "study" / "conftest.py"
    _spec = importlib.util.spec_from_file_location("study_support", _path)
    study_support = importlib.util.module_from_spec(_spec)
    sys.modules["study_support"] = study_support
    _spec.loader.exec_module(study_support)

pg_server = study_support.pg_server
pg = study_support.pg
db = study_support.db
session_factory = study_support.session_factory
