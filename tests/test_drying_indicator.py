#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""The pulsing "drying is running" icon in Fluidd's top bar (q2-drying.js), run with node against a tiny pretend page.

The icon sits left of Fluidd's "upload and print" button, next to the emergency stop, so it must do nothing on a click.
Skipped without node (GitHub's runners have it).
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "modules" / "fluidd-drying-button" / "files" / "q2-drying.js"
NODE = shutil.which("node")

PAGE = r"""
const fs = require('fs'), vm = require('vm');
class El {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.parentElement = null; this.attrs = {};
    this.listeners = []; this.handlers = {}; this.style = {}; this.dataset = {}; this.className = ''; this.id = ''; this.textContent = ''; }
  setAttribute(n, v) { this.attrs[n] = String(v); }
  getAttribute(n) { return n in this.attrs ? this.attrs[n] : null; }
  addEventListener(n, f) { this.listeners.push(n); this.handlers[n] = f; }
  focus() {}
  set value(v) { this.typed = String(v); }
  get value() { return this.typed || ''; }
  removeEventListener() {}
  appendChild(c) { return this.insertBefore(c, null); }
  insertBefore(c, ref) { c.remove(); const i = ref ? this.children.indexOf(ref) : this.children.length;
    this.children.splice(i, 0, c); c.parentElement = this; return c; }
  remove() { const p = this.parentElement; if (p) { p.children.splice(p.children.indexOf(this), 1); this.parentElement = null; } }
  get lastElementChild() { return this.children[this.children.length - 1] || null; }
  get nextElementSibling() { const p = this.parentElement; return p ? p.children[p.children.indexOf(this) + 1] || null : null; }
  all() { return this.children.reduce((a, c) => a.concat([c], c.all()), []); }
  getBoundingClientRect() { const r = this.rect || [0, 0]; return { left: r[0], right: r[1], width: r[1] - r[0] }; }
  querySelector(s) { if (s === 'input[type=file]') return this.all().find(e => e.tagName === 'INPUT') || null; return null; }
}
const body = new El('body'), head = new El('head'), bar = new El('div');
body.appendChild(bar);
function box(name, tag) { const d = new El('div'); d.id = name; d.appendChild(new El(tag || 'button')); bar.appendChild(d); return d; }
box('save'); box('estop'); box('upload', 'input'); box('bell'); box('menu');
const document = { body, head, hidden: false, createTextNode: t => { const n = new El('text'); n.textContent = t; return n; }, createElement: t => new El(t), createElementNS: (n, t) => new El(t),
  getElementById: id => body.all().concat(head.all()).find(e => e.id === id) || null,
  querySelector: s => s === 'header .toolbar-supplemental' ? bar : s === 'header .printer-title' ? name : null,
  addEventListener() {}, removeEventListener() {} };
const name = new El('div'); name.rect = [64, 152];   // the printer's name on a 375 px wide page
body.appendChild(name); const resized = [];
let reply = null; const intervals = [], periods = [], calls = [];
const ctx = { document, navigator: { language: 'pl' }, console,
  window: { addEventListener: (n, f) => { if (n === 'resize') resized.push(f); } }, MutationObserver: class { observe() {} },
  setTimeout: f => { f(); return 1; }, clearTimeout() {}, setInterval: (f, ms) => { intervals.push(f); periods.push(ms); return 1; }, clearInterval() {},
  fetch: (path, opt) => { calls.push(opt.method + ' ' + path);
    return reply === null ? Promise.reject(new Error('down')) : Promise.resolve({ ok: true, json: () => Promise.resolve(
      { result: { status: { multi_color_controller: { drying: reply } } } }) }); },
  getComputedStyle: () => ({}) };
const flush = () => new Promise(r => setImmediate(r));
async function tick() { intervals.forEach(f => f()); for (let i = 0; i < 5; i++) await flush(); }
function snap() { const m = document.getElementById('q2-drying-top');
  return { order: bar.children.map(c => c.id), tag: m && m.tagName, title: m && m.getAttribute('title'),
    listeners: m ? [m].concat(m.all()).reduce((a, e) => a.concat(e.listeners), []) : [],
    css: head.all().map(e => e.textContent).join('') }; }
(async () => {
  const out = {};
  const now = Date.now() / 1000;
  reply = {};
  vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
  await tick(); out.off = snap();
  reply = { extra: { dry_state: 1, end_time: now + 11 * 3600 + 20 * 60 - 5 } };
  await tick(); await tick(); out.on = snap();
  reply = { extra: { dry_state: 0, end_time: 0 } };
  await tick(); out.stopped = snap();
  reply = { box1: { dry_state: 1, end_time: 0 } };
  await tick(); out.box = snap();
  reply = null;
  await tick(); out.down = snap();
  // the room for the name: the first thing in the bar that takes space
  const set = (id, rect) => { bar.children.find(c => c.id === id).rect = rect; };
  const shown = () => name.style.visibility || 'visible';
  const resize = () => resized.forEach(f => f());
  set('save', [103, 143]); set('estop', [143, 143]); resize(); out.nameCrowded = shown();
  set('save', [143, 143]); set('upload', [183, 227]); resize(); out.nameWithoutSave = shown();
  set('save', [103, 143]); resize(); set('save', [700, 740]); resize(); out.nameWide = shown();
  out.calls = calls.slice();
  out.period = periods[0];
  // a command from the drying window: the icon follows at once, without waiting for the next look
  reply = {};
  await tick(); out.beforeClick = snap();
  ctx.window.q2Drying.open();
  const button = text => body.all().find(e => e.tagName === 'BUTTON' && e.textContent === text);
  const settle = async () => { for (let i = 0; i < 12; i++) await flush(); };
  await settle();
  out.options = body.all().filter(e => e.tagName === 'OPTION').map(o => [o.style.color, o.style.backgroundColor]);
  reply = { extra: { dry_state: 1, end_time: 0 } };
  button('Zatrzymaj suszenie').handlers.click(); await settle(); out.afterCommand = snap();
  reply = { extra: { dry_state: 0, end_time: 0 } };
  button('Zatrzymaj suszenie').handlers.click(); await settle(); out.afterStop = snap();
  console.log(JSON.stringify(out));
})();
"""


@unittest.skipUnless(NODE, "needs node (GitHub's runners have it)")
class DryingIndicatorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        run = subprocess.run([NODE, "-e", PAGE, str(JS)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        if run.returncode:
            raise AssertionError("node failed: %s" % run.stderr.strip())
        cls.out = json.loads(run.stdout)

    def test_nothing_in_the_top_bar_while_drying_is_off(self):
        for step in ("off", "stopped"):
            self.assertEqual(self.out[step]["order"], ["save", "estop", "upload", "bell", "menu"], step)

    def test_while_drying_the_icon_stands_left_of_upload_and_print_once(self):
        self.assertEqual(self.out["on"]["order"], ["save", "estop", "q2-drying-top", "upload", "bell", "menu"])
        self.assertIn("q2-drying-top", self.out["box"]["order"])  # a drying QIDI Box counts too

    def test_it_is_not_a_button_and_a_click_does_nothing(self):
        self.assertEqual(self.out["on"]["tag"], "DIV")
        self.assertEqual(self.out["on"]["listeners"], [])

    def test_pointing_at_it_tells_the_time_left(self):
        self.assertIn("Suszenie trwa", self.out["on"]["title"])
        self.assertIn("11 h 20 min", self.out["on"]["title"])
        self.assertEqual(self.out["box"]["title"], "Suszenie trwa")  # no end time: no time

    def test_it_pulses_and_is_not_red(self):
        css = self.out["on"]["css"]
        self.assertIn("#q2-drying-top", css)
        self.assertIn("animation:", css)
        self.assertIn("#fb8c00", css.split("#q2-drying-top", 1)[1].split("}", 1)[0])

    def test_the_printer_name_is_hidden_only_while_it_does_not_fit(self):
        """375 px wide Fluidd (2.12.2026): the buttons ran over the printer's name. The save button is not always there."""
        self.assertEqual(self.out["nameCrowded"], "hidden")
        self.assertEqual(self.out["nameWithoutSave"], "visible")   # zero-width things take no room
        self.assertEqual(self.out["nameWide"], "visible")

    def test_it_goes_away_when_the_printer_does_not_answer(self):
        self.assertNotIn("q2-drying-top", self.out["down"]["order"])

    def test_after_a_command_from_the_drying_window_the_icon_follows_at_once(self):
        self.assertNotIn("q2-drying-top", self.out["beforeClick"]["order"])
        self.assertIn("q2-drying-top", self.out["afterCommand"]["order"])
        self.assertNotIn("q2-drying-top", self.out["afterStop"]["order"])

    def test_a_drying_started_elsewhere_is_seen_within_three_seconds(self):
        self.assertEqual(self.out["period"], 3000)

    def test_the_filament_list_is_readable_on_the_dark_theme(self):
        """3.12.2026: black letters on the dark list of the browser."""
        self.assertEqual(len(self.out["options"]), 15)
        self.assertEqual({tuple(o) for o in self.out["options"]}, {("#fff", "#28282b")})
        self.assertNotIn("option{color:#000}", JS.read_text(encoding="utf-8"))

    def test_it_only_reads(self):
        self.assertTrue(self.out["calls"])
        self.assertEqual(set(self.out["calls"]), {"GET /printer/objects/query?multi_color_controller=drying"})


if __name__ == "__main__":
    unittest.main()
