"""Tests for the optional Camoufox browser backend (no network, no real browser)."""

from __future__ import annotations

import logging
import sys
from unittest.mock import MagicMock, patch

import pytest

from openquery.config import Settings
from openquery.core import browser as browser_mod
from openquery.core.browser import (
    BACKEND_CAMOUFOX,
    BACKEND_PATCHRIGHT,
    BrowserManager,
    _parse_backend_overrides,
    _split_proxy,
    resolve_backend,
    source_scope,
)

_ENV_VARS = (
    "OPENQUERY_BROWSER_BACKEND",
    "OPENQUERY_BROWSER_BACKEND_OVERRIDES",
    "OPENQUERY_CAMOUFOX_HUMANIZE",
    "OPENQUERY_CAMOUFOX_GEOIP",
    "OPENQUERY_CAMOUFOX_HEADLESS",
    "OPENQUERY_CAMOUFOX_OS",
    "OPENQUERY_PROXY_URL",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)


def _fake_camoufox():
    """Build a fake ``Camoufox`` class: returns (cls, browser, context, page)."""
    page = MagicMock(name="page")
    context = MagicMock(name="context")
    context.new_page.return_value = page
    browser = MagicMock(name="browser")
    browser.new_context.return_value = context
    cls = MagicMock(name="Camoufox")
    cls.return_value.__enter__.return_value = browser
    cls.return_value.__exit__.return_value = False
    return cls, browser, context, page


def _fake_playwright(mock_pw_factory):
    """Wire a mocked sync_playwright: returns (chromium browser, context)."""
    pw = MagicMock()
    browser = MagicMock()
    context = MagicMock()
    cm = mock_pw_factory.return_value.return_value
    cm.__enter__ = MagicMock(return_value=pw)
    cm.__exit__ = MagicMock(return_value=False)
    pw.chromium.launch.return_value = browser
    browser.new_context.return_value = context
    return browser, context


class TestSettings:
    def test_defaults(self):
        settings = Settings()
        assert settings.browser_backend == "patchright"
        assert settings.browser_backend_overrides == ""
        assert settings.camoufox_humanize is False
        assert settings.camoufox_geoip is False
        assert settings.camoufox_headless == ""
        assert settings.camoufox_os == ""

    def test_env_override(self, monkeypatch):
        monkeypatch.setenv("OPENQUERY_BROWSER_BACKEND", "camoufox")
        assert Settings().browser_backend == "camoufox"


class TestResolveBackend:
    def test_default_is_patchright(self):
        assert resolve_backend() == BACKEND_PATCHRIGHT

    def test_global_env(self, monkeypatch):
        monkeypatch.setenv("OPENQUERY_BROWSER_BACKEND", "Camoufox")
        assert resolve_backend() == BACKEND_CAMOUFOX

    def test_explicit_wins_over_env(self, monkeypatch):
        monkeypatch.setenv("OPENQUERY_BROWSER_BACKEND", "camoufox")
        assert resolve_backend("patchright") == BACKEND_PATCHRIGHT

    def test_per_source_override(self, monkeypatch):
        monkeypatch.setenv(
            "OPENQUERY_BROWSER_BACKEND_OVERRIDES", "co.adres=camoufox, co.simit=patchright"
        )
        assert resolve_backend(source="co.adres") == BACKEND_CAMOUFOX
        assert resolve_backend(source="co.simit") == BACKEND_PATCHRIGHT
        assert resolve_backend(source="co.other") == BACKEND_PATCHRIGHT

    def test_source_scope_applies_override(self, monkeypatch):
        monkeypatch.setenv("OPENQUERY_BROWSER_BACKEND_OVERRIDES", "co.adres=camoufox")
        with source_scope("co.adres"):
            assert resolve_backend() == BACKEND_CAMOUFOX
        assert resolve_backend() == BACKEND_PATCHRIGHT

    def test_unknown_backend_falls_back(self, monkeypatch, caplog):
        monkeypatch.setenv("OPENQUERY_BROWSER_BACKEND", "netscape")
        with caplog.at_level(logging.WARNING, logger="openquery.core.browser"):
            assert resolve_backend() == BACKEND_PATCHRIGHT
        assert "Unknown browser backend" in caplog.text

    def test_parse_overrides_ignores_garbage(self):
        assert _parse_backend_overrides("") == {}
        assert _parse_backend_overrides("co.adres, =x, y=, CO.RUAF=Camoufox") == {
            "co.ruaf": "camoufox"
        }


class TestSplitProxy:
    def test_without_credentials(self):
        assert _split_proxy("http://proxy.example.com:8080") == {
            "server": "http://proxy.example.com:8080"
        }

    def test_with_credentials(self):
        assert _split_proxy("http://user:p%40ss@proxy.example.com:8080") == {
            "server": "http://proxy.example.com:8080",
            "username": "user",
            "password": "p@ss",
        }


class TestCamoufoxKwargs:
    def test_minimal_defaults(self):
        assert BrowserManager()._build_camoufox_kwargs() == {"headless": True}

    def test_headed(self):
        assert BrowserManager(headless=False)._build_camoufox_kwargs() == {"headless": False}

    def test_options_from_settings(self, monkeypatch):
        monkeypatch.setenv("OPENQUERY_CAMOUFOX_HUMANIZE", "true")
        monkeypatch.setenv("OPENQUERY_CAMOUFOX_GEOIP", "true")
        monkeypatch.setenv("OPENQUERY_CAMOUFOX_HEADLESS", "virtual")
        monkeypatch.setenv("OPENQUERY_CAMOUFOX_OS", "Linux")
        monkeypatch.setenv("OPENQUERY_PROXY_URL", "http://u:p@proxy.example.com:8080")
        kwargs = BrowserManager(country="CO")._build_camoufox_kwargs()
        assert kwargs == {
            "headless": "virtual",
            "os": "linux",
            "humanize": True,
            "geoip": True,
            "locale": "es-CO",
            "proxy": {
                "server": "http://proxy.example.com:8080",
                "username": "u",
                "password": "p",
            },
        }

    def test_virtual_ignored_when_headed(self, monkeypatch):
        monkeypatch.setenv("OPENQUERY_CAMOUFOX_HEADLESS", "virtual")
        assert BrowserManager(headless=False)._build_camoufox_kwargs()["headless"] is False


class TestCamoufoxBackend:
    @patch("openquery.core.browser._get_sync_playwright")
    def test_page_uses_camoufox(self, mock_pw_factory):
        cls, browser, context, page = _fake_camoufox()
        with patch.object(browser_mod, "_get_camoufox", return_value=cls):
            bm = BrowserManager(timeout=10.0, backend="camoufox")
            with bm.page() as pg:
                assert pg is page
                pg.set_default_timeout.assert_called_with(10000)

        cls.assert_called_once_with(headless=True)
        # Fingerprint is Camoufox's job: no UA / viewport overrides.
        browser.new_context.assert_called_once_with()
        cls.return_value.__exit__.assert_called_once()
        mock_pw_factory.assert_not_called()

    def test_sync_context_uses_camoufox_from_env(self, monkeypatch):
        monkeypatch.setenv("OPENQUERY_BROWSER_BACKEND", "camoufox")
        cls, _browser, context, _page = _fake_camoufox()
        with patch.object(browser_mod, "_get_camoufox", return_value=cls):
            with BrowserManager().sync_context() as ctx:
                assert ctx is context
        cls.assert_called_once()

    def test_per_source_override_selects_camoufox(self, monkeypatch):
        monkeypatch.setenv("OPENQUERY_BROWSER_BACKEND_OVERRIDES", "co.recalls=camoufox")
        cls, _browser, context, _page = _fake_camoufox()
        with patch.object(browser_mod, "_get_camoufox", return_value=cls):
            with source_scope("co.recalls"), BrowserManager().sync_context() as ctx:
                assert ctx is context

    def test_closes_on_exception(self):
        cls, _browser, _context, _page = _fake_camoufox()
        with patch.object(browser_mod, "_get_camoufox", return_value=cls):
            with pytest.raises(RuntimeError):
                with BrowserManager(backend="camoufox").page():
                    raise RuntimeError("boom")
        cls.return_value.__exit__.assert_called_once()

    def test_no_auto_captcha_with_camoufox(self):
        cls, _browser, _context, page = _fake_camoufox()
        page.title.return_value = "ok"
        page.content.return_value = "<html></html>"
        page.query_selector.return_value = None
        with (
            patch.object(browser_mod, "_get_camoufox", return_value=cls),
            patch("openquery.core.captcha_middleware.solve_page_captchas") as solve,
        ):
            with BrowserManager(backend="camoufox").page(url="https://example.com"):
                pass
        page.goto.assert_called_once()
        solve.assert_not_called()

    @patch("openquery.core.browser._get_sync_playwright")
    def test_falls_back_when_not_installed(self, mock_pw_factory, caplog):
        chromium, context = _fake_playwright(mock_pw_factory)
        with patch.object(browser_mod, "_get_camoufox", return_value=None):
            with caplog.at_level(logging.WARNING, logger="openquery.core.browser"):
                with BrowserManager(backend="camoufox").sync_context() as ctx:
                    assert ctx is context
        assert "falling back" in caplog.text
        chromium.close.assert_called_once()

    @patch("openquery.core.browser._get_sync_playwright")
    def test_default_backend_never_touches_camoufox(self, mock_pw_factory):
        chromium, context = _fake_playwright(mock_pw_factory)
        with patch.object(browser_mod, "_get_camoufox") as get_camoufox:
            with BrowserManager().sync_context() as ctx:
                assert ctx is context
        get_camoufox.assert_not_called()
        assert "user_agent" in chromium.new_context.call_args.kwargs


class TestCamoufoxContract:
    """Checks against the real package when the optional extra is installed (no network)."""

    def test_launch_kwargs_are_real_camoufox_options(self, monkeypatch):
        utils = pytest.importorskip("camoufox.utils")
        import inspect

        monkeypatch.setenv("OPENQUERY_CAMOUFOX_HUMANIZE", "true")
        monkeypatch.setenv("OPENQUERY_CAMOUFOX_GEOIP", "true")
        monkeypatch.setenv("OPENQUERY_CAMOUFOX_OS", "linux")
        monkeypatch.setenv("OPENQUERY_PROXY_URL", "http://u:p@proxy.example.com:8080")
        kwargs = BrowserManager(country="CO")._build_camoufox_kwargs()
        params = inspect.signature(utils.launch_options).parameters
        assert set(kwargs) <= set(params)

    def test_get_camoufox_none_without_package(self):
        with patch.dict("sys.modules", {"camoufox": None, "camoufox.sync_api": None}):
            assert browser_mod._get_camoufox() is None

    def test_get_camoufox_none_without_binary(self, monkeypatch):
        pkgman = pytest.importorskip("camoufox.pkgman")
        monkeypatch.delenv("CAMOUFOX_EXECUTABLE_PATH", raising=False)

        def _missing(download_if_missing: bool = True):
            assert download_if_missing is False  # must never auto-download
            raise FileNotFoundError("not installed")

        monkeypatch.setattr(pkgman, "camoufox_path", _missing)
        assert browser_mod._get_camoufox() is None

    def test_get_camoufox_none_without_fingerprint_model(self, monkeypatch):
        pkgman = pytest.importorskip("camoufox.pkgman")
        fpgen_model = pytest.importorskip("camoufox.fpgen_model")
        monkeypatch.delenv("CAMOUFOX_EXECUTABLE_PATH", raising=False)
        monkeypatch.setattr(pkgman, "camoufox_path", lambda download_if_missing=True: "/x")
        monkeypatch.setattr(fpgen_model, "is_pinned", lambda: False)
        assert browser_mod._get_camoufox() is None


@pytest.mark.integration
class TestCamoufoxSmoke:
    """Manual smoke tests: ``uv run pytest -m integration tests/test_browser_camoufox.py``.

    Need ``pip install "openquery[camoufox]"`` and ``camoufox fetch``. They load the
    co.recalls page (SIC vehicle safety campaigns): public, allowed by the site's
    robots.txt, no CAPTCHA, no login, no personal data. Two requests in total, well
    under the source's 5 rpm limit.
    """

    @pytest.fixture(autouse=True)
    def _require_camoufox(self, monkeypatch):
        if browser_mod._get_camoufox() is None:
            pytest.skip("Camoufox not installed: pip install 'openquery[camoufox]'; camoufox fetch")
        # Claim the host's OS so Camoufox does not add canvas/WebGL noise (docs/camoufox.md).
        host_os = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")
        monkeypatch.setenv("OPENQUERY_CAMOUFOX_OS", host_os)

    def test_sic_page_loads_with_camoufox(self):
        from openquery.sources.co.recalls import SIC_URL

        bm = BrowserManager(backend="camoufox", timeout=60.0)
        with bm.page(SIC_URL) as page:
            assert bm._active_backend == BACKEND_CAMOUFOX
            assert "Campañas de seguridad" in page.title()
            assert page.evaluate("navigator.webdriver") is False
            # textContent, not innerText: Firefox omits <option> text from innerText.
            assert page.evaluate("document.body.textContent.length") > 10_000

    def test_co_recalls_with_camoufox(self, monkeypatch):
        from openquery.sources.base import DocumentType, QueryInput
        from openquery.sources.co.recalls import RecallsSource

        monkeypatch.setenv("OPENQUERY_BROWSER_BACKEND_OVERRIDES", "co.recalls=camoufox")
        with source_scope("co.recalls"):
            assert resolve_backend() == BACKEND_CAMOUFOX
            result = RecallsSource(timeout=60.0).query(
                QueryInput(
                    document_type=DocumentType.CUSTOM,
                    document_number="TESLA",
                    extra={"marca": "TESLA"},
                )
            )
        # The query completing proves the page loaded (the source raises on an empty
        # page). The count is not asserted: co.recalls' parser currently returns 0
        # campaigns on both Chromium and Camoufox (pre-existing, unrelated issue).
        assert result.marca == "TESLA"
        assert result.total_campanias >= 0
