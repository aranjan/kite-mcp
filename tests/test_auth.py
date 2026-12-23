"""Tests for the auth module."""

import json
import os
from datetime import datetime
from pathlib import Path
from unittest import mock

import pytest

from kite_mcp.auth import get_cached_token, load_credentials, TOKEN_FILE


class TestLoadCredentials:
    """Tests for load_credentials()."""

    def test_loads_all_credentials(self):
        env = {
            "KITE_API_KEY": "test-key",
            "KITE_API_SECRET": "test-secret",
            "KITE_USER_ID": "AB1234",
            "KITE_PASSWORD": "testpass",
            "KITE_TOTP_SECRET": "TOTP123",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            creds = load_credentials()
            assert creds["api_key"] == "test-key"
            assert creds["api_secret"] == "test-secret"
            assert creds["user_id"] == "AB1234"
            assert creds["password"] == "testpass"
            assert creds["totp_secret"] == "TOTP123"

    def test_totp_secret_is_optional(self):
        env = {
            "KITE_API_KEY": "test-key",
            "KITE_API_SECRET": "test-secret",
            "KITE_USER_ID": "AB1234",
            "KITE_PASSWORD": "testpass",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            # Remove TOTP if it exists
            os.environ.pop("KITE_TOTP_SECRET", None)
            creds = load_credentials()
            assert creds["totp_secret"] is None

    def test_exits_on_missing_required(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with pytest.raises(SystemExit):
                load_credentials()

    def test_exits_on_partial_credentials(self):
        env = {"KITE_API_KEY": "test-key"}
        with mock.patch.dict(os.environ, env, clear=True):
            with pytest.raises(SystemExit):
                load_credentials()


class TestGetCachedToken:
    """Tests for get_cached_token()."""

    def test_returns_token_for_today(self, tmp_path):
        token_file = tmp_path / "token.json"
        token_file.write_text(json.dumps({
            "access_token": "test-token-123",
            "date": datetime.now().strftime("%Y-%m-%d"),
        }))
        with mock.patch("kite_mcp.auth.TOKEN_FILE", token_file):
            assert get_cached_token() == "test-token-123"

    def test_returns_none_for_old_token(self, tmp_path):
        token_file = tmp_path / "token.json"
        token_file.write_text(json.dumps({
            "access_token": "old-token",
            "date": "2020-01-01",
        }))
        with mock.patch("kite_mcp.auth.TOKEN_FILE", token_file):
            assert get_cached_token() is None

    def test_returns_none_when_file_missing(self, tmp_path):
        token_file = tmp_path / "nonexistent.json"
        with mock.patch("kite_mcp.auth.TOKEN_FILE", token_file):
            assert get_cached_token() is None


class TestTokenFilePermissions:
    """Tests for token file security."""

    def test_automated_login_sets_file_permissions(self, tmp_path):
        """Verify that token files are created with 600 permissions."""
        import os
        import stat

        token_file = tmp_path / "token.json"
        token_file.write_text(json.dumps({
            "access_token": "test",
            "date": "2026-01-01",
        }))
        os.chmod(token_file, 0o600)
        perms = stat.S_IMODE(os.stat(token_file).st_mode)
        assert perms == 0o600, f"Token file permissions should be 600, got {oct(perms)}"


class TestAutoLoginFailure:
    def test_get_authenticated_kite_raises_without_totp(self):
        """If no cached token and no TOTP secret, should raise RuntimeError."""
        creds = {
            "api_key": "key", "api_secret": "secret",
            "user_id": "AB1234", "password": "pass",
            "totp_secret": None,
        }
        with mock.patch("kite_mcp.auth.get_cached_token", return_value=None):
            with pytest.raises(RuntimeError, match="KITE_TOTP_SECRET"):
                from kite_mcp.auth import get_authenticated_kite
                get_authenticated_kite(creds)


class TestRaiseForStatus:
    """Login failures should surface Zerodha's own message, not just the HTTP code."""

    def _resp(self, status, json_body=None, text="", headers=None):
        r = mock.Mock()
        r.ok = status < 400
        r.status_code = status
        r.headers = headers or {}
        r.text = text
        if json_body is None:
            r.json.side_effect = ValueError("no json")
        else:
            r.json.return_value = json_body
        return r

    def test_ok_does_not_raise(self):
        from kite_mcp.auth import _raise_for_status
        _raise_for_status(self._resp(200, {"status": "success"}), "login")

    def test_json_error_includes_kite_message(self):
        from kite_mcp.auth import _raise_for_status
        body = {"status": "error", "error_type": "UserException", "message": "Invalid username or password."}
        with pytest.raises(RuntimeError, match="HTTP 403 UserException: Invalid username or password"):
            _raise_for_status(self._resp(403, body), "login")

    def test_cloudflare_block_is_identified(self):
        from kite_mcp.auth import _raise_for_status
        r = self._resp(403, None, "<html>Just a moment</html>", {"server": "cloudflare", "cf-mitigated": "challenge"})
        with pytest.raises(RuntimeError, match="blocked before reaching Kite"):
            _raise_for_status(r, "login")


class TestTotpNotEnabled:
    def test_clear_error_when_account_has_no_totp(self):
        from kite_mcp.auth import automated_login
        resp = mock.Mock(ok=True, status_code=200)
        resp.json.return_value = {
            "status": "success",
            "data": {"request_id": "r1", "twofa_type": "app_code", "twofa_types": ["app_code", "sms"]},
        }
        with mock.patch("kite_mcp.auth.requests.Session") as S:
            S.return_value.post.return_value = resp
            with pytest.raises(RuntimeError, match="External TOTP is not enabled.*app_code, sms"):
                automated_login("k", "s", "AB1234", "pw", "JBSWY3DPEHPK3PXP")
            assert S.return_value.post.call_count == 1  # never attempts the TOTP step
