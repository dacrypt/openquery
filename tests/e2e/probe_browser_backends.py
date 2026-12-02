#!/usr/bin/env python3
"""Compare browser backends on the landing pages of WAF-blocked sources.

Loads each source's page ONCE per backend (default Patchright/Chromium and Camoufox),
without filling or submitting any form and without any personal data, and reports
whether the page loaded or why not. Use it from the network where the sources are
normally queried before enabling Camoufox for any of them (see docs/camoufox.md).

Usage:
    uv sync --extra camoufox && uv run camoufox fetch
    uv run python tests/e2e/probe_browser_backends.py              # default candidates
    uv run python tests/e2e/probe_browser_backends.py co.adres     # selected sources

Sources whose page shows a CAPTCHA or a login are reported as such: they are not
supported with the Camoufox backend and nothing here tries to get past them.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from openquery.core.browser import (  # noqa: E402
    BACKEND_CAMOUFOX,
    BACKEND_PATCHRIGHT,
    BrowserManager,
    _get_camoufox,
    _wait_for_challenges,
)
from openquery.sources import get_source  # noqa: E402

# Marked as WAF / 403 blocked without CAPTCHA in docs/test_results.md.
DEFAULT_CANDIDATES = [
    "co.adres",
    "co.libreta_militar",
    "co.rethus",
    "co.seguridad_social",
    "co.inpec",
]

BLOCK_MARKERS = (
    "access denied",
    "request rejected",
    "request unsuccessful",
    "incapsula",
    "forbidden",
    "just a moment",
    "unusual traffic",
)
CAPTCHA_MARKERS = ("g-recaptcha", "recaptcha", "hcaptcha", "cf-turnstile", "captcha")
PAUSE_SECONDS = 10  # between page loads; far below every source's rate limit


def probe(url: str, backend: str) -> str:
    """Load ``url`` once with ``backend`` and return a one-line verdict."""
    start = time.monotonic()
    try:
        bm = BrowserManager(backend=backend, timeout=45.0)
        with bm.sync_context() as ctx:
            page = ctx.new_page()
            resp = page.goto(url, wait_until="domcontentloaded", timeout=45_000)
            _wait_for_challenges(page, timeout_ms=15_000)
            html = page.content().lower()
            title = page.title()
            status = resp.status if resp else None
    except Exception as e:  # report, never retry
        return f"ERROR {str(e).splitlines()[0][:100]} ({time.monotonic() - start:.1f}s)"

    if any(m in html or m in title.lower() for m in BLOCK_MARKERS) or (status or 0) >= 400:
        verdict = "BLOCKED"
    elif any(m in html for m in CAPTCHA_MARKERS):
        verdict = "LOADED+CAPTCHA (not supported with Camoufox)"
    else:
        verdict = "LOADED"
    return f"{verdict} status={status} title={title[:40]!r} ({time.monotonic() - start:.1f}s)"


def main(names: list[str]) -> None:
    backends = [BACKEND_PATCHRIGHT]
    if _get_camoufox() is not None:
        backends.append(BACKEND_CAMOUFOX)
    else:
        print("Camoufox not installed — probing the default backend only.\n")

    for name in names:
        url = get_source(name).meta().url
        print(f"{name}  {url}")
        for backend in backends:
            print(f"  {backend:10} {probe(url, backend)}", flush=True)
            time.sleep(PAUSE_SECONDS)


if __name__ == "__main__":
    main(sys.argv[1:] or DEFAULT_CANDIDATES)
