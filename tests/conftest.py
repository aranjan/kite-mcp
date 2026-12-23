"""Keep tests away from the user's real log, audit and token files."""

import os
import tempfile
from pathlib import Path

import pytest

# Must be set before kite_mcp.auth is imported: its logger opens the file at import time.
_TMP = Path(tempfile.mkdtemp(prefix="kite-mcp-tests-"))
os.environ["KITE_MCP_LOG_FILE"] = str(_TMP / "kite-mcp.log")


@pytest.fixture(autouse=True)
def _isolate_files(tmp_path, monkeypatch):
    monkeypatch.setattr("kite_mcp.server.AUDIT_LOG", tmp_path / "trading-audit.log")
    monkeypatch.setattr("kite_mcp.auth.TOKEN_FILE", tmp_path / "token.json")
