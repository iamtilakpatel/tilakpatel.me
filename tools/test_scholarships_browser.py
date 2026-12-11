#!/usr/bin/env python3
"""Browser regression tests for the production scholarship page.

Run with: python3 tools/test_scholarships_browser.py

The harness serves the real built page (current canonical dataset) and a second,
temporary build rendered from the fictional fixtures in tools/scholarship_fixtures.py.
Nothing is written into content/, dist/ or the repository: both sites are served
from temporary directories and the fixture records never enter a published build.

It drives headless Chrome over the DevTools Protocol using the same stdlib client
as tools/cdp_check.py, so it has no third-party dependency.
"""

from __future__ import annotations

import functools
import http.server
import io
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import build  # noqa: E402
from cdp_check import CDP, CHROME  # noqa: E402
from scholarship_fixtures import fixture_dataset  # noqa: E402

FAILURES: list[str] = []
CHECKS = 0


def check(name, value, expected=True):
    global CHECKS
    CHECKS += 1
    ok = value == expected
    if not ok:
        FAILURES.append(f"{name}: got {value!r}, expected {expected!r}")
        print(f"  ✗ {name}: got {value!r}, expected {expected!r}")
    else:
        print(f"  ✓ {name}")


def check_true(name, value):
    check(name, bool(value), True)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def serve(root: Path):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *args, **kwargs: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def build_fixture_site(destination: Path, scholarships=None):
    data = json.loads((ROOT / "content" / "data.json").read_text(encoding="utf-8"))
    opportunities = json.loads((ROOT / "content" / "opportunities.json").read_text(encoding="utf-8"))
    with redirect_stdout(io.StringIO()):
        build.use_output(destination)
        try:
            build.clean_dist()
            build.render_site(data, build.collect_posts(), opportunities,
                              scholarships if scholarships is not None else fixture_dataset())
            build.copy_assets()
        finally:
            build.use_output(build.DIST_PATH)


class Browser:
    def __init__(self, tmp: Path):
        self.port = free_port()
        self.profile = tmp / "chrome-profile"
        self.chrome = subprocess.Popen(
            [
                CHROME,
                "--headless=new",
                "--disable-gpu",
                f"--remote-debugging-port={self.port}",
                "--no-first-run",
                "--no-default-browser-check",
                f"--user-data-dir={self.profile}",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json", timeout=1)
                break
            except Exception:
                time.sleep(0.25)
        time.sleep(0.4)
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json", timeout=3) as response:
            targets = [item for item in json.load(response) if item.get("type") == "page"]
        self.cdp = CDP(targets[0]["webSocketDebuggerUrl"])
        self.send("Page.enable")
        self.send("Runtime.enable")
        self.send("Log.enable")
        self.send("Emulation.setDeviceMetricsOverride",
                  {"width": 1440, "height": 1000, "deviceScaleFactor": 1, "mobile": False})
        self.send(
            "Page.addScriptToEvaluateOnNewDocument",
            {
                "source": (
                    "window.__errors = [];"
                    "window.addEventListener('error', function (event) { window.__errors.push(String(event.message)); });"
                    "window.addEventListener('unhandledrejection', function () { window.__errors.push('unhandled rejection'); });"
                )
            },
        )

    def send(self, method, params=None):
        self.cdp.next_id += 1
        message_id = self.cdp.next_id
        self.cdp.send(json.dumps({"id": message_id, "method": method, "params": params or {}}))
        self.cdp.until(id_=message_id, timeout=10)
        return message_id

    def js(self, expression):
        try:
            return self.cdp.evaluate(expression)
        except (KeyError, TypeError):
            return None

    def navigate(self, url, settle=0.9):
        self.send("Page.navigate", {"url": url})
        for _ in range(100):
            if self.js("document.readyState") == "complete" and self.js("!!document.querySelector('main')"):
                break
            time.sleep(0.1)
        time.sleep(settle)

    def reload(self, settle=0.9):
        self.send("Page.reload", {"ignoreCache": True})
        for _ in range(80):
            if self.js("document.readyState") == "complete":
                break
            time.sleep(0.1)
        time.sleep(settle)

    def viewport(self, width, height=900, mobile=False):
        self.send("Emulation.setDeviceMetricsOverride",
                  {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": mobile})
        time.sleep(0.35)

    def close(self):
        self.chrome.terminate()
        try:
            self.chrome.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.chrome.kill()


def main():
    tmp = Path(tempfile.mkdtemp(prefix="schp-browser-"))
    fixture_site = tmp / "fixture-site"
    fixture_site.mkdir()
    build_fixture_site(fixture_site)
    empty_site = tmp / "empty-site"
    empty_site.mkdir()
    empty_scholarships = fixture_dataset()
    empty_scholarships["records"] = []
    build_fixture_site(empty_site, empty_scholarships)

    dist_server, dist_url = serve(ROOT / "dist")
    fixture_server, fixture_url = serve(fixture_site)
    empty_server, empty_url = serve(empty_site)
    browser = Browser(tmp)

    canonical_url = dist_url + "/resources/scholarships/"
    fixture_page = fixture_url + "/resources/scholarships/"
    empty_page = empty_url + "/resources/scholarships/"
    canonical_count = len(json.loads((ROOT / "content/scholarships.json").read_text(encoding="utf-8"))["records"])

    try:
        print("\n[current canonical dataset]")
        browser.navigate(canonical_url)
        check("canonical records rendered", browser.js("document.querySelectorAll('.schp-card').length"), canonical_count)
        if canonical_count == 0:
            check_true("empty state visible", browser.js("!document.getElementById('schp-empty').hidden"))
            check_true(
                "empty state is honest",
                "No scholarship records have been published yet." in (browser.js("document.body.innerText") or ""),
            )
            check("no filter controls without records", browser.js("!!document.getElementById('schp-controls')"), False)
        else:
            check_true("nonempty canonical state", browser.js("document.getElementById('schp-empty').hidden"))
            check("filter controls with records", browser.js("!!document.getElementById('schp-controls')"), True)
        check("noindex, nofollow", browser.js("document.querySelector('meta[name=robots]').content"), "noindex, nofollow")
        check(
            "hub navigation marks scholarships",
            browser.js("document.querySelector('.ress-hubnav [aria-current=page]').textContent.trim()"),
            "Scholarships",
        )
        canonical_errors = browser.js("JSON.stringify(window.__errors)")
        check("no console errors", canonical_errors, "[]")

        print("\n[isolated empty fixture]")
        browser.navigate(empty_page)
        check("empty fixture renders zero cards", browser.js("document.querySelectorAll('.schp-card').length"), 0)
        check_true("empty fixture message visible", browser.js("!document.getElementById('schp-empty').hidden"))
        check_true(
            "empty fixture message is honest",
            "No scholarship records have been published yet." in (browser.js("document.body.innerText") or ""),
        )
        check("empty fixture hides filter controls", browser.js("!!document.getElementById('schp-controls')"), False)
        check("empty fixture remains unlisted", browser.js("document.querySelector('meta[name=robots]').content"), "noindex, nofollow")

        print("\n[fixture dataset]")
        browser.navigate(fixture_page)
        browser.js("localStorage.clear()")
        browser.reload()
        check("nine records", browser.js("document.querySelectorAll('.schp-card').length"), 9)
        check("each card has a stored availability chip", browser.js("document.querySelectorAll('[data-stored-chip]').length"), 9)
        check("two computed apply-now chips", browser.js("document.querySelectorAll('.schp-chip--apply-now').length"), 2)
        check(
            "an expired-round record never shows apply-now",
            browser.js("document.querySelector('[data-cycle-id=\"fixture-orbit-2026\"] .schp-chip--apply-now') === null"),
            True,
        )
        check(
            "stored chips use the canonical vocabulary",
            browser.js(
                "Array.from(document.querySelectorAll('[data-stored-chip]')).map(n => n.className).filter(c => c.indexOf('apply_now') !== -1).length"
            ),
            0,
        )
        check("all records counted", browser.js("document.getElementById('schp-count').textContent"), "9 scholarships")

        def set_filter(control, value):
            browser.js(
                "(function(){var n=document.getElementById('%s');n.value=%s;"
                "n.dispatchEvent(new Event('change',{bubbles:true}));})()"
                % (control, json.dumps(value))
            )
            time.sleep(0.2)
            return browser.js("document.getElementById('schp-count').textContent")

        check("open-for-applications view", set_filter("schp-eligibility", "open_now"), "4 scholarships")
        set_filter("schp-eligibility", "all")
        check("deadline passed view", set_filter("schp-deadline", "passed"), "3 scholarships")
        set_filter("schp-deadline", "all")
        check("award floor uses published maxima", set_filter("schp-award", "5000"), "2 scholarships")
        check("upper limit excludes unknown maxima", set_filter("schp-award", "under2000"), "2 scholarships")
        check(
            "a minimum-only award never satisfies an upper limit",
            browser.js("document.querySelector('[data-cycle-id=\"fixture-trailhead-ongoing\"]') === null"),
            True,
        )
        set_filter("schp-award", "")
        check("currency filter", set_filter("schp-currency", "EUR"), "1 scholarship")
        set_filter("schp-currency", "")
        browser.js(
            "document.getElementById('schp-search').value='riverbend';"
            "document.getElementById('schp-search').dispatchEvent(new Event('input',{bubbles:true}))"
        )
        time.sleep(0.2)
        check("search", browser.js("document.getElementById('schp-count').textContent"), "1 scholarship")
        browser.js("document.getElementById('schp-reset').click()")
        time.sleep(0.2)
        check("reset restores all records", browser.js("document.getElementById('schp-count').textContent"), "9 scholarships")

        print("\n[detail dialog]")
        browser.js("document.querySelector('[data-detail=\"fixture-northstar-2027\"]').click()")
        time.sleep(0.3)
        check("dialog opens", browser.js("document.getElementById('schp-detail').open"), True)
        check("focus moves into the dialog", browser.js("document.activeElement.id"), "schp-detail-close")
        detail_text = (browser.js("document.getElementById('schp-detail-body').innerText") or "").lower()
        check_true("detail shows the award", "advertised per recipient" in detail_text)
        check_true("detail shows the documented lifetime maximum", "$20,000" in detail_text)
        check_true("detail shows the application rules", "required" in detail_text)
        check_true("detail shows official links", "official page" in detail_text)
        check_true("detail explains an advisory comparison", "add a profile" in detail_text)
        browser.js("document.getElementById('schp-detail-close').click()")
        time.sleep(0.2)
        check(
            "focus returns to the opening control",
            browser.js("document.activeElement.getAttribute('data-detail')"),
            "fixture-northstar-2027",
        )

        print("\n[bookmark and tracker]")
        browser.js("document.querySelector('[data-bookmark=\"fixture-northstar-2027\"]').click()")
        time.sleep(0.3)
        check(
            "bookmark control reflects state",
            browser.js("document.querySelector('[data-bookmark=\"fixture-northstar-2027\"]').getAttribute('aria-pressed')"),
            "true",
        )
        check("saved metric", browser.js("document.getElementById('schp-metric-saved').textContent"), "1")
        browser.js("document.getElementById('schp-saved-only').click()")
        time.sleep(0.2)
        check("bookmarked-only filter", browser.js("document.getElementById('schp-count').textContent"), "1 scholarship")
        browser.js("document.getElementById('schp-saved-only').click()")
        browser.reload()
        check(
            "bookmark persists across reload",
            browser.js("document.querySelector('[data-bookmark=\"fixture-northstar-2027\"]').getAttribute('aria-pressed')"),
            "true",
        )

        browser.js("document.getElementById('schp-tab-tracker').click()")
        time.sleep(0.3)
        check("tracker panel visible", browser.js("document.getElementById('schp-panel-tracker').hidden"), False)
        check("tracker lists the saved record", browser.js("document.querySelectorAll('.schp-track-card').length"), 1)
        browser.js(
            "(function(){var s=document.querySelector('.schp-track-card select');s.value='applied';"
            "s.dispatchEvent(new Event('change',{bubbles:true}));})()"
        )
        time.sleep(0.3)
        check("submitted applications metric", browser.js("document.getElementById('schp-metric-submitted').textContent"), "1")
        browser.js(
            "(function(){var t=document.querySelector('.schp-track-card textarea');t.value='Sent transcript.';"
            "t.dispatchEvent(new Event('change',{bubbles:true}));})()"
        )
        time.sleep(0.3)
        browser.reload()
        browser.js("document.getElementById('schp-tab-tracker').click()")
        time.sleep(0.3)
        check(
            "notes persist across reload",
            browser.js("document.querySelector('.schp-track-card textarea').value"),
            "Sent transcript.",
        )

        print("\n[profile matching]")
        browser.js("document.getElementById('schp-tab-profile').click()")
        time.sleep(0.2)
        browser.js(
            "(function(){document.getElementById('schp-p-age').value='18';"
            "document.getElementById('schp-p-grade').value='12';"
            "document.getElementById('schp-p-gradyear').value='2029';"
            "document.getElementById('schp-p-state').value='IL';"
            "document.getElementById('schp-p-gpa').value='3.9';"
            "document.getElementById('schp-p-gpascale').value='4';})()"
        )
        browser.js("document.getElementById('schp-profile-save').click()")
        time.sleep(0.4)
        check("profile summary is populated", browser.js("document.getElementById('schp-profile-summary').textContent.indexOf('grade 12') !== -1"), True)
        check("profile stored under the scholarship namespace", browser.js("!!localStorage.getItem('tpr.resources.v1.scholarships.profile')"), True)
        check("engineering storage untouched", browser.js("localStorage.getItem('tpr.resources.v1.personal')"), None)
        check("mismatch chips appear", browser.js("document.querySelectorAll('.schp-match--mismatch').length > 0"), True)
        check("conditional record is verification, not compatible", browser.js("document.querySelector('[data-cycle-id=\"fixture-riverbend-2027\"] .schp-match--verify') !== null"), True)
        check("local residency stays verification", browser.js("document.querySelector('[data-cycle-id=\"fixture-atlas-2027\"] .schp-match--verify') !== null"), True)
        browser.js("document.getElementById('schp-tab-discover').click()")
        time.sleep(0.2)
        check("mismatch filter", set_filter("schp-eligibility", "mismatch"), "2 scholarships")
        check("compatible filter", set_filter("schp-eligibility", "compatible"), "3 scholarships")
        check(
            "compatible filter excludes a conditional record",
            browser.js("document.querySelector('[data-cycle-id=\"fixture-riverbend-2027\"]') === null"),
            True,
        )
        check(
            "compatible filter excludes a local-residency record",
            browser.js("document.querySelector('[data-cycle-id=\"fixture-atlas-2027\"]') === null"),
            True,
        )
        set_filter("schp-eligibility", "all")

        print("\n[keyboard and theme]")
        browser.js("document.getElementById('schp-tab-discover').focus()")
        browser.js(
            "document.getElementById('schp-tab-discover').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}))"
        )
        time.sleep(0.2)
        check(
            "arrow keys move between tabs",
            browser.js("document.getElementById('schp-tab-tracker').getAttribute('aria-selected')"),
            "true",
        )
        browser.js("document.getElementById('schp-tab-discover').click()")
        browser.js("document.getElementById('schp-tab-discover').focus()")
        theme_before = browser.js("getComputedStyle(document.body).backgroundColor")
        browser.js("document.querySelector('.theme-toggle').click()")
        time.sleep(0.4)
        theme_after = browser.js("getComputedStyle(document.body).backgroundColor")
        check("theme toggle changes the surface", theme_before != theme_after, True)

        print("\n[responsive widths]")
        for width in (320, 375, 768, 1024, 1440):
            browser.viewport(width)
            overflow = browser.js(
                "document.documentElement.scrollWidth - document.documentElement.clientWidth"
            )
            check("no horizontal overflow at %dpx" % width, overflow, 0)

        print("\n[storage failure]")
        browser.viewport(1440)
        browser.send("Emulation.setScriptExecutionDisabled", {"value": False})
        browser.send(
            "Page.addScriptToEvaluateOnNewDocument",
            {
                "source": (
                    "Storage.prototype.setItem = function () { throw new Error('blocked'); };"
                    "window.confirm = function () { return true; };"
                )
            },
        )
        browser.navigate(fixture_page)
        browser.js("localStorage.clear()")
        browser.reload()
        browser.js("document.querySelector('[data-bookmark=\"fixture-northstar-2027\"]').click()")
        time.sleep(0.3)
        message = browser.js("document.getElementById('schp-tracker-msg').textContent") or ""
        check_true("failed writes are reported", "blocked saving" in message)

        print("\n[without JavaScript]")
        browser.send("Emulation.setScriptExecutionDisabled", {"value": True})
        browser.navigate(fixture_page)
        check("server-rendered records remain readable", browser.js("document.querySelectorAll('.schp-card').length"), 9)
        check_true(
            "requirements remain visible without JavaScript",
            "Award basis" in (browser.js("document.getElementById('schp-results').textContent") or ""),
        )
        browser.send("Emulation.setScriptExecutionDisabled", {"value": False})
        browser.navigate(fixture_page)
        check("no console errors on the fixture page", browser.js("window.__errors.length"), 0)

        print(f"\n{CHECKS - len(FAILURES)}/{CHECKS} checks passed")
        if FAILURES:
            print("\nFAILURES")
            for failure in FAILURES:
                print(" -", failure)
            return 1
        print("ALL SCHOLARSHIP BROWSER CHECKS PASSED")
        return 0
    finally:
        browser.close()
        dist_server.shutdown()
        fixture_server.shutdown()
        empty_server.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
