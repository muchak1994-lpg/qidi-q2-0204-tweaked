#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""fluidd-fixes: no "502 Bad Gateway" window while Moonraker restarts.

Fluidd opens a red window for a failed web request and keeps it until someone closes it. While Moonraker restarts the
web server answers 502, although Fluidd's own "Connecting to moonraker" screen already says what is going on. The
module silences 502 only; every other error is shown as before.

HANDLER is the original error handler of QIDI's Fluidd 1.30.5 (assets/index-DlFvHGAh.js, GPL-3.0). The module's
changes are applied to it and it is run with node. On a PC that has QIDI's files the built bundle is checked too.
"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build  # noqa: E402

BUNDLE = "/home/qidi/fluidd/assets/index-DlFvHGAh.js"
STOCK_BUNDLE = ROOT / "work" / "stock" / "files" / BUNDLE.lstrip("/")
NODE = shutil.which("node")

HANDLER = (r'''a=o=>{var u,d,p;let l;if(!o.response||o.code==="ERR_NETWORK")return o.message&&(l=o.message),'''
           r'''ye.debug(l||"Network error"),Promise.reject(o);typeof o.response.data=="object"?'''
           r'''l=(u=o.response.data.error)==null?void 0:u.message:l=o.response.data;'''
           r'''const c=((d=o.config)==null?void 0:d.url)||"";switch(o.response.status){'''
           r'''case 500:ye.debug(o.response.status,o.message,l),br.$emit(l||"Server error",{type:"error"});break;'''
           r'''case 502:case 400:ye.debug(o.response.status,o.message,l),'''
           r'''s[o.response.status].includes(c)||br.$emit(l||"Server error",{type:"error"});break;'''
           r'''case 401:(p=o.config)!=null&&p.withAuth&&r.dispatch("auth/logout");break;'''
           r'''case 404:ye.debug(o.response.status,o.message,l);break;'''
           r'''default:ye.debug(o.response.status,o.message),br.$emit(l||"Server error",{type:"error"})}'''
           r'''return Promise.reject(o)}''')
START, END = "a=o=>{var u,d,p;let l;", "return Promise.reject(o)}"

# what Fluidd defines around the handler; "shown" collects the windows it would open
HARNESS = """
const shown = [];
const ye = {debug() {}}, r = {dispatch() {}};
const br = {$emit(message, options) { shown.push([message, options.type]); }};
const s = {400: ["/access/login"], 502: ["/access/oneshot_token", "/access/user"]};
let a;
HANDLER_HERE;
const error = JSON.parse(require("fs").readFileSync(0, "utf-8"));
a(error).catch(() => {}).then(() => console.log(JSON.stringify(shown)));
"""

NGINX_502 = ("<html>\r\n<head><title>502 Bad Gateway</title></head>\r\n<body>\r\n<center><h1>502 Bad Gateway</h1>"
             "</center>\r\n<hr><center>nginx/1.18.0</center>\r\n</body>\r\n</html>\r\n")


def changed(text):
    """The module's changes to the bundle that apply to this piece of it, and how many did."""
    edits = next(m for m in build.load_modules() if m["id"] == "fluidd-fixes")["files"][BUNDLE]["edits"]
    mine = [(old, new) for old, new in edits if old in text]
    return build.apply_edits(text.encode("utf-8"), mine, "the error handler").decode("utf-8"), len(mine)


def error(status, data=None, url="/server/info"):
    return {"message": "Request failed with status code %d" % status, "config": {"url": url},
            "response": {"status": status, "data": {} if data is None else data}}


def windows(handler, failure):
    """The windows Fluidd would open for this failed request."""
    run = subprocess.run([NODE, "-e", HARNESS.replace("HANDLER_HERE", handler)], input=json.dumps(failure),
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    if run.returncode:
        raise AssertionError("node failed: %s" % run.stderr.strip())
    return json.loads(run.stdout)


# every other kind of failure, and what Fluidd shows for it
OTHERS = [
    (error(500, {"error": {"message": "broken"}}), [["broken", "error"]]),
    (error(503, {"error": {"message": "Klippy Disconnected"}}), [["Klippy Disconnected", "error"]]),
    (error(504, "<html>504 Gateway Time-out</html>"), [["<html>504 Gateway Time-out</html>", "error"]]),
    (error(400, {"error": {"message": "bad request"}}), [["bad request", "error"]]),
    (error(403), [["Server error", "error"]]),
    (error(400, url="/access/login"), []),
    (error(401), []),
    (error(404), []),
    ({"message": "Network Error", "code": "ERR_NETWORK"}, []),
]


class ChangeTest(unittest.TestCase):
    def test_one_change_of_the_module_applies_to_the_error_handler(self):
        new, count = changed(HANDLER)
        self.assertEqual(count, 1)
        self.assertNotEqual(new, HANDLER)


@unittest.skipUnless(NODE, "needs node (GitHub's runners have it)")
class WindowsTest(unittest.TestCase):
    def test_the_original_opens_a_window_for_502(self):
        self.assertEqual(windows(HANDLER, error(502, NGINX_502)), [[NGINX_502, "error"]])

    def test_no_window_for_502(self):
        new = changed(HANDLER)[0]
        for url in ("/server/info", "/server/files/list", "/printer/objects/query", "/access/user", ""):
            with self.subTest(url=url):
                self.assertEqual(windows(new, error(502, NGINX_502, url)), [])

    def test_other_errors_are_shown_as_before(self):
        new = changed(HANDLER)[0]
        for failure, shown in OTHERS:
            with self.subTest(failure=failure):
                self.assertEqual(windows(HANDLER, failure), shown)
                self.assertEqual(windows(new, failure), shown)


@unittest.skipUnless(NODE and STOCK_BUNDLE.is_file(), "needs node and QIDI's files (a PC that has built the project)")
class BuiltBundleTest(unittest.TestCase):
    def test_the_built_bundle_opens_no_window_for_502_and_still_shows_other_errors(self):
        module = next(m for m in build.load_modules() if m["id"] == "fluidd-fixes")
        files = build.build([module], stock_reader=lambda path: STOCK_BUNDLE.read_bytes(), with_sources=False)[0]
        text = files[BUNDLE].decode("utf-8")
        self.assertEqual(text.count(START), 1)
        start = text.index(START)
        handler = text[start:text.index(END, start) + len(END)]
        self.assertEqual(windows(handler, error(502, NGINX_502)), [])
        for failure, shown in OTHERS:
            with self.subTest(failure=failure):
                self.assertEqual(windows(handler, failure), shown)


if __name__ == "__main__":
    unittest.main()
