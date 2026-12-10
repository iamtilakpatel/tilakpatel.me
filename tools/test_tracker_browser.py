#!/usr/bin/env python3
"""Browser regression tests for the unified personal tracker.

Run with: python3 tools/test_tracker_browser.py

Serves a temporary build rendered with the fictional scholarship fixtures so the
tracker can label both modules. Personal data is seeded into localStorage only;
no personal or fixture record is written into content/, dist/ or the repository.

Covers: combined list, filters, metrics, status isolation, orphan preservation,
v1 import, v2 preview/merge/replace/conflicts, selective restore, storage failure
and rollback, hostile/oversized backups, responsive widths, themes and no-JS.
"""

from __future__ import annotations

import base64
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from cdp_check import CDP  # noqa: E402
from test_scholarships_browser import Browser as BaseBrowser  # noqa: E402
from test_scholarships_browser import build_fixture_site, serve  # noqa: E402

FAILURES: list[str] = []
CHECKS = 0
ENGINEERING_STORE = "tpr.resources.v1.personal"
SCHOLARSHIP_STORE = "tpr.resources.v1.scholarships.tracker"
PROFILE_STORE = "tpr.resources.v1.scholarships.profile"
SHOTS = Path("/tmp/p4-shots")


def check(name, value, expected=True):
    global CHECKS
    CHECKS += 1
    if value == expected:
        print(f"  ✓ {name}")
    else:
        FAILURES.append(f"{name}: got {value!r}, expected {expected!r}")
        print(f"  ✗ {name}: got {value!r}, expected {expected!r}")


def check_true(name, value):
    check(name, bool(value), True)


class Tab:
    """A second real browser tab in the same profile (so it shares localStorage)."""

    def __init__(self, ws_url):
        self.cdp = CDP(ws_url)
        self.send("Page.enable")
        self.send("Runtime.enable")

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

    def ready(self, settle=0.9):
        for _ in range(100):
            if self.js("document.readyState") == "complete" and self.js("!!document.querySelector('main')"):
                break
            time.sleep(0.1)
        time.sleep(settle)

    def close(self):
        try:
            self.send("Page.close")
        except Exception:
            pass
        try:
            self.cdp.sock.close()
        except Exception:
            pass


class Browser(BaseBrowser):
    def open_tab(self, url):
        import urllib.parse
        import urllib.request

        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/json/new?{urllib.parse.quote(url, safe=':/?=&')}",
            method="PUT",
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            info = json.load(response)
        tab = Tab(info["webSocketDebuggerUrl"])
        tab.ready()
        return tab

    def shot(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.cdp.next_id += 1
        message_id = self.cdp.next_id
        self.cdp.send(
            json.dumps(
                {
                    "id": message_id,
                    "method": "Page.captureScreenshot",
                    "params": {"format": "png", "captureBeyondViewport": True},
                }
            )
        )
        message = self.cdp.until(id_=message_id, timeout=15)
        data = message["result"]["data"]
        path.write_bytes(base64.b64decode(data))


ENGINEERING = {
    "gmu-assip-2027": {
        "status": "applied",
        "note": "Submitted the form.",
        "favorite": True,
        "next_action": "Wait for a reply",
        "reminder_on": "2027-01-10",
        "updated_at": "2026-12-01T10:00:00Z",
    },
    "fermilab-saturday-morning-quantum-2027": {
        "status": "interested",
        "note": "Ask my physics teacher for a reference.",
        "favorite": True,
        "next_action": "Email the mentor",
        "reminder_on": "",
        "updated_at": "2026-12-02T10:00:00Z",
    },
    "orphan-engineering-2027": {
        "status": "preparing",
        "note": "Keep this note even if the public record disappears.",
        "favorite": True,
        "next_action": "Find the new application page",
        "reminder_on": "",
        "updated_at": "2026-12-03T10:00:00Z",
    },
}

SCHOLARSHIPS = {
    "fixture-riverbend-2027": {
        "status": "applied",
        "notes": "Essay draft is ready.",
        "nextAction": "Upload the final essay",
        "reminder": "2027-01-15",
        "received": None,
        "currency": "USD",
        "updatedAt": "2026-12-04T10:00:00Z",
    },
    "fixture-northstar-2027": {
        "status": "awarded",
        "notes": "Award letter arrived.",
        "nextAction": "",
        "reminder": "",
        "received": 1200,
        "currency": "USD",
        "updatedAt": "2026-12-05T10:00:00Z",
    },
    "fixture-kepler-2028": {
        "status": "awarded",
        "notes": "",
        "nextAction": "",
        "reminder": "",
        "received": 300,
        "currency": "EUR",
        "updatedAt": "2026-12-06T10:00:00Z",
    },
    "orphan-scholarship-2027": {
        "status": "interested",
        "notes": "Saved before the listing changed.",
        "nextAction": "Check the provider site",
        "reminder": "",
        "received": None,
        "currency": "",
        "updatedAt": "2026-12-07T10:00:00Z",
    },
}


def import_js(payload, filename="backup.json"):
    text = json.dumps(payload)
    return (
        "(function(){var text=%s;var file=new File([text],%s,{type:'application/json'});"
        "var dt=new DataTransfer();dt.items.add(file);var input=document.getElementById('trk-import');"
        "input.files=dt.files;input.dispatchEvent(new Event('change',{bubbles:true}));})()"
        % (json.dumps(text), json.dumps(filename))
    )


def main():
    tmp = Path(tempfile.mkdtemp(prefix="trk-browser-"))
    site = tmp / "site"
    site.mkdir()
    build_fixture_site(site)
    server, url = serve(site)
    browser = Browser(tmp)
    page = url + "/resources/tracker/"
    empty_page = page

    try:
        print("\n[empty state]")
        browser.navigate(page)
        browser.js("localStorage.clear()")
        browser.reload()
        check("no cards without saved records", browser.js("document.querySelectorAll('.trk-card').length"), 0)
        check("honest empty state visible", browser.js("!document.getElementById('trk-empty').hidden"), True)
        check_true("empty state says nothing is saved", "Nothing saved yet." in (browser.js("document.body.innerText") or ""))
        check("saved metric starts at zero", browser.js("document.getElementById('trk-metric-saved').textContent"), "0")
        check("awards metric starts empty", browser.js("document.getElementById('trk-metric-awards').textContent"), "—")
        check("hub navigation marks the tracker", browser.js("document.querySelector('.ress-hubnav [aria-current=page]').textContent.trim()"), "My Tracker")
        check("tracker is noindex", browser.js("document.querySelector('meta[name=robots]').content"), "noindex, nofollow")
        check("no console errors on the empty page", browser.js("JSON.stringify(window.__errors)"), "[]")

        print("\n[combined records]")
        browser.js(
            "localStorage.setItem(%s, %s);localStorage.setItem(%s, %s);"
            "localStorage.setItem('unrelated.key', 'do-not-touch');"
            % (
                json.dumps(ENGINEERING_STORE),
                json.dumps(json.dumps(ENGINEERING)),
                json.dumps(SCHOLARSHIP_STORE),
                json.dumps(json.dumps(SCHOLARSHIPS)),
            )
        )
        browser.reload()
        check("seven saved records", browser.js("document.querySelectorAll('.trk-card').length"), 7)
        check("three engineering records", browser.js("document.querySelectorAll('.trk-badge--engineering').length"), 3)
        check("four scholarship records", browser.js("document.querySelectorAll('.trk-badge--scholarships').length"), 4)
        check("two orphan badges", browser.js("document.querySelectorAll('.trk-badge--orphan').length"), 2)
        check(
            "orphan engineering note is displayed",
            browser.js(
                "document.querySelector('[data-key=\"engineering:orphan-engineering-2027\"] textarea').value"
            ),
            "Keep this note even if the public record disappears.",
        )
        check(
            "orphan scholarship note is displayed",
            browser.js(
                "document.querySelector('[data-key=\"scholarships:orphan-scholarship-2027\"] textarea').value"
            ),
            "Saved before the listing changed.",
        )
        check("count line", browser.js("document.getElementById('trk-count').textContent"), "7 of 7 saved items")
        check("saved metric", browser.js("document.getElementById('trk-metric-saved').textContent"), "7")
        check("upcoming metric", browser.js("document.getElementById('trk-metric-upcoming').textContent"), "1")
        check("submitted metric", browser.js("document.getElementById('trk-metric-submitted').textContent"), "4")
        awards = browser.js("document.getElementById('trk-metric-awards').textContent")
        check_true("USD award total shown", "$1,200" in awards)
        check_true("EUR award total shown separately", "€300" in awards)
        check(
            "engineering status values are unchanged in storage",
            browser.js("JSON.parse(localStorage.getItem('tpr.resources.v1.personal'))['gmu-assip-2027'].status"),
            "applied",
        )
        check(
            "scholarship status values are unchanged in storage",
            browser.js("JSON.parse(localStorage.getItem('%s'))['fixture-riverbend-2027'].status" % SCHOLARSHIP_STORE),
            "applied",
        )

        print("\n[filtering and sorting]")
        browser.js("(function(){var n=document.getElementById('trk-module');n.value='engineering';n.dispatchEvent(new Event('change',{bubbles:true}));})()")
        check("module filter", browser.js("document.querySelectorAll('.trk-card').length"), 3)
        browser.js("document.getElementById('trk-reset').click()")
        browser.js("(function(){var n=document.getElementById('trk-status');n.value='submitted';n.dispatchEvent(new Event('change',{bubbles:true}));})()")
        check("status-group filter", browser.js("document.querySelectorAll('.trk-card').length"), 2)
        browser.js("document.getElementById('trk-reset').click()")
        browser.js("(function(){var n=document.getElementById('trk-search');n.value='riverbend';n.dispatchEvent(new Event('input',{bubbles:true}));})()")
        check("search", browser.js("document.querySelectorAll('.trk-card').length"), 1)
        browser.js("document.getElementById('trk-reset').click()")
        browser.js("(function(){var n=document.getElementById('trk-deadline');n.value='30';n.dispatchEvent(new Event('change',{bubbles:true}));})()")
        check("closing within 30 days", browser.js("document.querySelectorAll('.trk-card').length"), 1)
        browser.js("document.getElementById('trk-reset').click()")
        browser.js("(function(){var n=document.getElementById('trk-sort');n.value='title';n.dispatchEvent(new Event('change',{bubbles:true}));})()")
        check(
            "title sort starts alphabetically",
            browser.js("document.querySelector('.trk-card-title').textContent.trim()"),
            "Fermilab Saturday Morning Quantum",
        )
        browser.js("document.getElementById('trk-reset').click()")

        print("\n[edit and storage isolation]")
        check(
            "status selects use each module vocabulary",
            browser.js(
                "Array.from(document.querySelectorAll('.trk-card')).find(function(c){return c.getAttribute('data-key')==='engineering:gmu-assip-2027';}).querySelector('select').value"
            ),
            "applied",
        )
        before_scholarship = browser.js("localStorage.getItem('%s')" % SCHOLARSHIP_STORE)
        browser.js(
            "(function(){var card=document.querySelector('[data-key=\"engineering:gmu-assip-2027\"]');"
            "var s=card.querySelector('select');s.value='interview';s.dispatchEvent(new Event('change',{bubbles:true}));})()"
        )
        time.sleep(0.3)
        check(
            "engineering status writes to the v1 store",
            browser.js("JSON.parse(localStorage.getItem('%s'))['gmu-assip-2027'].status" % ENGINEERING_STORE),
            "interview",
        )
        check(
            "engineering favourite is preserved",
            browser.js("JSON.parse(localStorage.getItem('%s'))['gmu-assip-2027'].favorite" % ENGINEERING_STORE),
            True,
        )
        check(
            "engineering note is preserved",
            browser.js("JSON.parse(localStorage.getItem('%s'))['gmu-assip-2027'].note" % ENGINEERING_STORE),
            "Submitted the form.",
        )
        check("scholarship store untouched by an engineering edit", browser.js("localStorage.getItem('%s')" % SCHOLARSHIP_STORE), before_scholarship)

        before_engineering = browser.js("localStorage.getItem('%s')" % ENGINEERING_STORE)
        browser.js(
            "(function(){var card=document.querySelector('[data-key=\"scholarships:fixture-riverbend-2027\"]');"
            "var t=card.querySelector('textarea');t.value='Final essay uploaded.';t.dispatchEvent(new Event('change',{bubbles:true}));})()"
        )
        time.sleep(0.3)
        check(
            "scholarship notes write to the scholarship store",
            browser.js("JSON.parse(localStorage.getItem('%s'))['fixture-riverbend-2027'].notes" % SCHOLARSHIP_STORE),
            "Final essay uploaded.",
        )
        check("engineering store untouched by a scholarship edit", browser.js("localStorage.getItem('%s')" % ENGINEERING_STORE), before_engineering)
        check(
            "unrelated browser storage is preserved",
            browser.js("localStorage.getItem('unrelated.key')"),
            "do-not-touch",
        )
        browser.reload()
        check("seven records after reload", browser.js("document.querySelectorAll('.trk-card').length"), 7)
        check(
            "orphan engineering record survives reload",
            browser.js("!!JSON.parse(localStorage.getItem('%s'))['orphan-engineering-2027']" % ENGINEERING_STORE),
            True,
        )
        check(
            "orphan scholarship record survives reload",
            browser.js("!!JSON.parse(localStorage.getItem('%s'))['orphan-scholarship-2027']" % SCHOLARSHIP_STORE),
            True,
        )

        print("\n[screenshots]")
        browser.viewport(1440, 1000)
        browser.shot(SHOTS / "tracker-desktop-light.png")
        browser.js("document.querySelector('.theme-toggle').click()")
        time.sleep(0.4)
        browser.shot(SHOTS / "tracker-desktop-dark.png")
        browser.viewport(390, 900, mobile=True)
        browser.shot(SHOTS / "tracker-mobile-dark.png")
        browser.js("document.querySelector('.theme-toggle').click()")
        time.sleep(0.4)
        browser.shot(SHOTS / "tracker-mobile-light.png")
        browser.viewport(1440, 1000)

        print("\n[export]")
        browser.js("window.URL.createObjectURL = function(){ return 'blob:stub'; }; HTMLAnchorElement.prototype.click = function(){};")
        browser.js("document.getElementById('trk-export').click()")
        time.sleep(0.3)
        export_message = browser.js("document.getElementById('trk-list-message').textContent") or ""
        check_true("export reports success", "Combined backup exported" in export_message)
        check_true("export warns the file is private", "keep the file somewhere secure" in export_message)

        print("\n[v1 import]")
        v1 = {
            "kind": "personal_backup",
            "schema_version": "1.0",
            "exported_at": "2026-12-09T12:00:00Z",
            "personal": {
                "usna-summer-stem-2027": {
                    "status": "interested",
                    "note": "Restored from a v1 file.",
                    "favorite": True,
                    "next_action": "Check the application window",
                    "reminder_on": "",
                    "updated_at": "2026-12-08T12:00:00Z",
                }
            },
        }
        browser.js(import_js(v1, "engineering-v1.json"))
        time.sleep(0.5)
        summary = browser.js("document.getElementById('trk-import-summary').textContent") or ""
        check_true("v1 backup preview identifies version 1.0", "Backup version 1.0" in summary)
        check("scholarships are disabled for a v1 file", browser.js("document.getElementById('trk-module-scholarships').disabled"), True)
        browser.js("document.getElementById('trk-import-apply').click()")
        time.sleep(0.5)
        check("v1 import adds the engineering record", browser.js("document.querySelectorAll('.trk-card').length"), 8)
        check(
            "v1 record keeps its exact v1 fields",
            browser.js(
                "JSON.parse(localStorage.getItem('%s'))['usna-summer-stem-2027']" % ENGINEERING_STORE
            ),
            v1["personal"]["usna-summer-stem-2027"],
        )
        check(
            "v1 restore message",
            "Personal backup restored" in (browser.js("document.getElementById('trk-list-message').textContent") or ""),
            True,
        )

        print("\n[v2 conflict]")
        stored = browser.js("JSON.parse(localStorage.getItem('%s'))['fixture-riverbend-2027']" % SCHOLARSHIP_STORE)
        conflicting = {
            "kind": "personal_backup",
            "schema_version": "2.0",
            "exported_at": "2026-12-09T12:00:00Z",
            "personal": {},
            "scholarships": {
                "fixture-riverbend-2027": dict(stored, notes="Conflicting note from the backup."),
            },
        }
        browser.js(import_js(conflicting, "conflict-v2.json"))
        time.sleep(0.5)
        check("conflict block visible", browser.js("document.querySelectorAll('.trk-conflict').length"), 1)
        check("apply is blocked until resolved", browser.js("document.getElementById('trk-import-apply').disabled"), True)
        check(
            "both conflict choices are offered",
            browser.js("document.querySelectorAll('.trk-conflict input[type=radio]').length"),
            2,
        )
        browser.js("document.querySelector('.trk-conflict input[value=incoming]').click()")
        time.sleep(0.3)
        check("apply becomes available", browser.js("document.getElementById('trk-import-apply').disabled"), False)
        browser.js("document.getElementById('trk-import-apply').click()")
        time.sleep(0.5)
        check(
            "chosen backup version is stored",
            browser.js("JSON.parse(localStorage.getItem('%s'))['fixture-riverbend-2027'].notes" % SCHOLARSHIP_STORE),
            "Conflicting note from the backup.",
        )

        print("\n[selective replace]")
        replace_payload = {
            "kind": "personal_backup",
            "schema_version": "2.0",
            "exported_at": "2026-12-09T12:00:00Z",
            "personal": {
                "usna-summer-stem-2027": v1["personal"]["usna-summer-stem-2027"],
            },
            "scholarships": {},
        }
        before_scholarship = browser.js("localStorage.getItem('%s')" % SCHOLARSHIP_STORE)
        browser.js(import_js(replace_payload, "replace-v2.json"))
        time.sleep(0.4)
        check(
            "an empty incoming module is not selected by default",
            browser.js("document.getElementById('trk-module-scholarships').checked"),
            False,
        )
        browser.js("document.querySelector('input[name=trk-mode][value=replace]').click()")
        time.sleep(0.3)
        browser.js("window.confirm = function(){ return true; };")
        browser.js("document.getElementById('trk-import-apply').click()")
        time.sleep(0.5)
        check(
            "replace drops engineering records not in the backup",
            browser.js("!!JSON.parse(localStorage.getItem('%s'))['gmu-assip-2027']" % ENGINEERING_STORE),
            False,
        )
        check(
            "replace keeps the unselected scholarship module intact",
            browser.js("localStorage.getItem('%s')" % SCHOLARSHIP_STORE),
            before_scholarship,
        )

        print("\n[storage failure and rollback]")
        before_engineering = browser.js("localStorage.getItem('%s')" % ENGINEERING_STORE)
        before_scholarship = browser.js("localStorage.getItem('%s')" % SCHOLARSHIP_STORE)
        rollback_payload = {
            "kind": "personal_backup",
            "schema_version": "2.0",
            "exported_at": "2026-12-09T12:00:00Z",
            "personal": {
                "gmu-assip-2027": ENGINEERING["gmu-assip-2027"],
            },
            "scholarships": {
                "fixture-northstar-2027": SCHOLARSHIPS["fixture-northstar-2027"],
            },
        }
        browser.js(import_js(rollback_payload, "rollback-v2.json"))
        time.sleep(0.4)
        browser.js(
            "window.__origSetItem = Storage.prototype.setItem;"
            "Storage.prototype.setItem = function(k,v){"
            "if(k==='tpr.resources.v1.scholarships.tracker'){throw new Error('quota');}"
            "return window.__origSetItem.call(this,k,v);};"
        )
        browser.js("document.getElementById('trk-import-apply').click()")
        time.sleep(0.5)
        rollback_message = browser.js("document.getElementById('trk-import-message').textContent") or ""
        check_true("failed restore is reported", "could not be saved" in rollback_message)
        check_true("rollback is reported truthfully", "rolled back" in rollback_message)
        check(
            "engineering write was rolled back",
            browser.js("localStorage.getItem('%s')" % ENGINEERING_STORE),
            before_engineering,
        )
        check(
            "scholarship write never succeeded",
            browser.js("localStorage.getItem('%s')" % SCHOLARSHIP_STORE),
            before_scholarship,
        )
        browser.js("Storage.prototype.setItem = window.__origSetItem;")
        browser.js("document.getElementById('trk-import-cancel').click()")

        print("\n[invalid and hostile files]")
        browser.js(import_js({"schema_version": "2.0", "kind": "snapshot", "records": []}, "dataset.json"))
        time.sleep(0.4)
        check_true(
            "research dataset rejected",
            "research data" in (browser.js("document.getElementById('trk-import-message').textContent") or "").lower(),
        )
        browser.js(import_js({"kind": "personal_backup", "schema_version": "9.9", "exported_at": "2026-12-09T12:00:00Z"}, "future.json"))
        time.sleep(0.4)
        check_true(
            "unknown version rejected",
            "version" in (browser.js("document.getElementById('trk-import-message').textContent") or "").lower(),
        )
        browser.js(
            "(function(){var f=new File(['{not json'],'broken.json',{type:'application/json'});"
            "var dt=new DataTransfer();dt.items.add(f);var i=document.getElementById('trk-import');"
            "i.files=dt.files;i.dispatchEvent(new Event('change',{bubbles:true}));})()"
        )
        time.sleep(0.4)
        check_true(
            "malformed JSON rejected",
            "not valid JSON" in (browser.js("document.getElementById('trk-import-message').textContent") or ""),
        )
        pollution = (
            '{"kind":"personal_backup","schema_version":"2.0","exported_at":"2026-12-09T12:00:00Z",'
            '"personal":{"__proto__":{"polluted":true}},"scholarships":{}}'
        )
        browser.js(
            "(function(){var f=new File([%s],'proto.json',{type:'application/json'});"
            "var dt=new DataTransfer();dt.items.add(f);var i=document.getElementById('trk-import');"
            "i.files=dt.files;i.dispatchEvent(new Event('change',{bubbles:true}));})()" % json.dumps(pollution)
        )
        time.sleep(0.4)
        check_true(
            "prototype pollution rejected",
            "personal" in (browser.js("document.getElementById('trk-import-message').textContent") or "").lower()
            or "dangerous" in (browser.js("document.getElementById('trk-import-message').textContent") or "").lower(),
        )
        check("prototype was not polluted", browser.js("({}).polluted === undefined"), True)
        browser.js(
            "(function(){var f=new File(['x'.repeat(2000001)],'big.json',{type:'application/json'});"
            "var dt=new DataTransfer();dt.items.add(f);var i=document.getElementById('trk-import');"
            "i.files=dt.files;i.dispatchEvent(new Event('change',{bubbles:true}));})()"
        )
        time.sleep(0.4)
        check_true(
            "oversized file rejected",
            "too large" in (browser.js("document.getElementById('trk-import-message').textContent") or ""),
        )
        browser.js("document.getElementById('trk-import-cancel').click()")

        print("\n[outdated tab and export size]")
        # Re-seed the two stores: the import tests above restored other values.
        browser.js(
            "localStorage.setItem(%s, %s);localStorage.setItem(%s, %s);"
            % (
                json.dumps(ENGINEERING_STORE),
                json.dumps(json.dumps(ENGINEERING)),
                json.dumps(SCHOLARSHIP_STORE),
                json.dumps(json.dumps(SCHOLARSHIPS)),
            )
        )
        browser.reload()
        browser.viewport(1440, 1000)
        browser.js("document.getElementById('trk-export').click()")
        time.sleep(0.3)
        export_message = browser.js("document.getElementById('trk-list-message').textContent") or ""
        check_true("export reports the file size", "KB)" in export_message)
        check_true(
            "export warns that the file is private",
            "keep the file somewhere secure" in export_message,
        )
        # Simulate another tab writing a newer version of one record: the storage
        # event does not fire for same-document writes, so this page stays stale.
        browser.js(
            "(function(){var key=%s;var map=JSON.parse(localStorage.getItem(key));"
            "map['gmu-assip-2027'].status='accepted';"
            "map['gmu-assip-2027'].next_action='Accept the offer';"
            "map['gmu-assip-2027'].updated_at='2026-12-09T09:00:00Z';"
            "localStorage.setItem(key, JSON.stringify(map));})()" % json.dumps(ENGINEERING_STORE)
        )
        check(
            "the page still shows the older in-memory status",
            browser.js(
                "document.querySelector('[data-key=\"engineering:gmu-assip-2027\"] select').value"
            ),
            "applied",
        )
        browser.js(
            "(function(){var n=document.querySelector('[data-key=\"engineering:gmu-assip-2027\"] textarea');"
            "n.value='Edited in this tab';n.dispatchEvent(new Event('change',{bubbles:true}));})()"
        )
        time.sleep(0.3)
        check(
            "the edit is saved",
            browser.js("JSON.parse(localStorage.getItem('%s'))['gmu-assip-2027'].note" % ENGINEERING_STORE),
            "Edited in this tab",
        )
        check(
            "the newer status from the other tab survives",
            browser.js("JSON.parse(localStorage.getItem('%s'))['gmu-assip-2027'].status" % ENGINEERING_STORE),
            "accepted",
        )
        check(
            "the other tab's next action survives",
            browser.js(
                "JSON.parse(localStorage.getItem('%s'))['gmu-assip-2027'].next_action" % ENGINEERING_STORE
            ),
            "Accept the offer",
        )
        check(
            "the stale tab is told what happened",
            "another tab" in (browser.js("document.getElementById('trk-list-message').textContent") or "").lower(),
            True,
        )
        check(
            "the other saved record is untouched",
            browser.js(
                "JSON.parse(localStorage.getItem('%s'))['fermilab-saturday-morning-quantum-2027'].note"
                % ENGINEERING_STORE
            ),
            "Ask my physics teacher for a reference.",
        )
        check(
            "the other module is untouched",
            browser.js(
                "JSON.parse(localStorage.getItem('%s'))['fixture-riverbend-2027'].notes" % SCHOLARSHIP_STORE
            ),
            "Essay draft is ready.",
        )

        print("\n[second real tab]")
        # Real cross-tab behaviour, not a simulated same-document write: a second
        # page in the same profile shares localStorage, and Chrome delivers a
        # `storage` event to the first tab. This proves the live-sync path; it
        # does not prove a transactional guarantee (see the design doc).
        browser.js(
            "localStorage.setItem(%s, %s);localStorage.setItem(%s, %s);"
            % (
                json.dumps(ENGINEERING_STORE),
                json.dumps(json.dumps(ENGINEERING)),
                json.dumps(SCHOLARSHIP_STORE),
                json.dumps(json.dumps(SCHOLARSHIPS)),
            )
        )
        browser.reload()
        browser.js("document.getElementById('trk-list-message').textContent = ''")
        other = browser.open_tab(page)
        try:
            check(
                "the second tab renders the same saved records",
                other.js("document.querySelectorAll('.trk-card').length"),
                7,
            )
            other.js(
                "(function(){var card=document.querySelector('[data-key=\"engineering:gmu-assip-2027\"]');"
                "var s=card.querySelector('select');s.value='accepted';"
                "s.dispatchEvent(new Event('change',{bubbles:true}));"
                "var t=card.querySelector('textarea');t.value='Accepted from the second tab.';"
                "t.dispatchEvent(new Event('change',{bubbles:true}));})()"
            )
            time.sleep(0.8)
            check(
                "the first tab receives the write without a reload",
                browser.js(
                    "document.querySelector('[data-key=\"engineering:gmu-assip-2027\"] select').value"
                ),
                "accepted",
            )
            check_true(
                "the first tab says it refreshed from the other tab",
                "another tab updated the tracker"
                in (browser.js("document.getElementById('trk-list-message').textContent") or "").lower(),
            )
            browser.js(
                "(function(){var n=document.querySelector('[data-key=\"engineering:gmu-assip-2027\"] textarea');"
                "n.value='Edited in the first tab';n.dispatchEvent(new Event('change',{bubbles:true}));})()"
            )
            time.sleep(0.4)
            check(
                "the first tab's edit keeps the second tab's status",
                browser.js(
                    "JSON.parse(localStorage.getItem('%s'))['gmu-assip-2027'].status" % ENGINEERING_STORE
                ),
                "accepted",
            )
            check(
                "the first tab's edit is saved",
                browser.js(
                    "JSON.parse(localStorage.getItem('%s'))['gmu-assip-2027'].note" % ENGINEERING_STORE
                ),
                "Edited in the first tab",
            )
            check(
                "the second tab never lost its own record set",
                other.js("document.querySelectorAll('.trk-card').length"),
                7,
            )
        finally:
            other.close()

        print("\n[oversized export warning]")
        # The production ceiling (2 MB) is not reachable through the UI: a note is
        # capped at 4000 characters and the record set is the published dataset.
        # Lower the ceiling for this check and drive the real export button, so
        # the warning branch itself is exercised in a browser instead of assumed.
        browser.js("window.TRK.MAX_BACKUP_BYTES = 512")
        browser.js("document.getElementById('trk-export').click()")
        time.sleep(0.6)
        oversized_message = browser.js("document.getElementById('trk-list-message').textContent") or ""
        check_true(
            "an oversized export warns that this page cannot restore it",
            "larger than the" in oversized_message
            and "this page can restore" in oversized_message,
        )
        check_true(
            "the warning still tells the visitor the data was exported",
            "manual copy" in oversized_message,
        )
        check(
            "the warning is not the success message",
            "keep the file somewhere secure" in oversized_message,
            False,
        )
        browser.js("window.TRK.MAX_BACKUP_BYTES = 2000000")
        browser.js("document.getElementById('trk-list-message').textContent = ''")

        print("\n[accessibility]")
        check("skip link present", browser.js("!!document.querySelector('.skip-link')"), True)
        check(
            "visible controls have accessible names",
            browser.js(
                "(function(){var bad=[];document.querySelectorAll('input,select,textarea,button').forEach(function(n){"
                "if(n.type==='hidden'||n.closest('[hidden]'))return;"
                "var name=(n.labels&&n.labels.length?n.labels[0].textContent:n.getAttribute('aria-label')||n.textContent)||'';"
                "if(!name.trim())bad.push(n.id||n.tagName);});return bad.join(',');})()"
            ),
            "",
        )
        check(
            "import panel controls are labelled",
            browser.js(
                "(function(){var bad=[];document.querySelectorAll('#trk-import-panel input, #trk-import-panel button').forEach(function(n){"
                "var name=(n.labels&&n.labels.length?n.labels[0].textContent:n.textContent)||'';"
                "if(!name.trim())bad.push(n.id||n.type);});return bad.join(',');})()"
            ),
            "",
        )

        print("\n[responsive widths and themes]")
        for width in (320, 390, 600, 768, 980, 1440):
            browser.viewport(width, 900, mobile=width < 600)
            overflow = browser.js("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            check("no horizontal overflow at %dpx" % width, overflow, 0)
        browser.viewport(1440, 1000)
        surface_before = browser.js("getComputedStyle(document.body).backgroundColor")
        browser.js("document.querySelector('.theme-toggle').click()")
        time.sleep(0.4)
        surface_after = browser.js("getComputedStyle(document.body).backgroundColor")
        check_true("theme toggle changes the surface", surface_before != surface_after)

        print("\n[without JavaScript]")
        browser.send("Emulation.setScriptExecutionDisabled", {"value": True})
        browser.navigate(page)
        check("no client-rendered cards without JavaScript", browser.js("document.querySelectorAll('.trk-card').length"), 0)
        check_true(
            "empty-state explanation remains readable",
            "Nothing saved yet." in (browser.js("document.body.innerText") or ""),
        )
        check_true(
            "backup privacy warning remains readable",
            "never uploaded" in (browser.js("document.body.innerText") or ""),
        )
        browser.send("Emulation.setScriptExecutionDisabled", {"value": False})
        browser.navigate(page)
        check("no console errors after the whole run", browser.js("JSON.stringify(window.__errors)"), "[]")

        print(f"\n{CHECKS - len(FAILURES)}/{CHECKS} checks passed")
        if FAILURES:
            print("\nFAILURES")
            for failure in FAILURES:
                print(" -", failure)
            return 1
        print("ALL TRACKER BROWSER CHECKS PASSED")
        return 0
    finally:
        browser.close()
        server.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
