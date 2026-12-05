#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""The "Spaghetti" switch in Fluidd, right under the chamber light: Fluidd's own switch row, driven by
printer.q2_spaghetti. q2-spaghetti-switch.js is run with node against a pretend page shaped like Fluidd's outputs card
(Vue 2.7 components as read in the factory 02.04 Fluidd bundle). Skipped without node (GitHub's runners have it).
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "modules" / "dark-mode-light"
JS = MODULE / "files" / "q2-spaghetti-switch.js"
NODE = shutil.which("node")

PAGE = r"""
const fs = require('fs'), vm = require('vm');
class El {
  constructor(tag, cls) { this.tagName = tag.toUpperCase(); this.nodeType = 1; this.children = []; this.parentElement = null;
    this.className = cls || ''; }
  appendChild(c) { return this.insertBefore(c, null); }
  insertBefore(c, ref) { c.remove(); const i = ref ? this.children.indexOf(ref) : this.children.length;
    this.children.splice(i, 0, c); c.parentElement = this; return c; }
  remove() { const p = this.parentElement; if (p) { p.children.splice(p.children.indexOf(this), 1); this.parentElement = null; } }
  sibling(step) { const p = this.parentElement; return p ? p.children[p.children.indexOf(this) + step] || null : null; }
  get nextElementSibling() { return this.sibling(1); }
  get nextSibling() { return this.sibling(1); }
  has(c) { return this.className.split(' ').includes(c); }
  all() { return this.children.reduce((a, c) => a.concat([c], c.all()), []); }
  querySelectorAll(s) { return this.all().filter(e => e.has(s.slice(1))); }
  contains(e) { return e === this || this.all().includes(e); }
}
function page(options) {
  const body = new El('body'), observers = [], made = [], sent = [], warnings = [], waits = new Set();
  const printer = {};
  if (!options.noObject) printer.q2_spaghetti = Object.assign({ available: 1, on: 1, n: 0 }, options.status || {});
  const store = { state: { printer: { printer } } };
  function Vue(o) { this.options = o; this.$parent = o.parent; this.$store = o.parent.$store; this.$vuetify = o.parent.$vuetify;
    this.destroyed = 0; made.push(this); }
  Vue.prototype.draw = function () {
    return this.options.render.call(this, function h(tag, data, children) {
      if (Array.isArray(data)) { children = data; data = {}; }
      return { tag, data: data || {}, children: children || [] };
    });
  };
  Vue.prototype.$mount = function () { this.draw(); this.$el = new El('div', 'q2-spaghetti-switch'); return this; };
  Vue.prototype.$destroy = function () { this.destroyed++; };
  function Switch() {}                                    // Fluidd's switch row
  Switch.super = Vue;
  const card = new El('div', 'v-card');
  body.appendChild(card);
  function output(key) {                                  // OutputItem > OutputPin > switch row > v-switch
    const item = card.appendChild(new El('div'));
    const el = item.appendChild(new El('div'));
    const row = el.appendChild(new El('div', 'layout'));
    row.appendChild(new El('div', 'v-input v-input--switch'));
    const view = { $props: { pin: { key } }, $el: el, $store: store, $vuetify: { theme: { dark: !options.light } },
      $waits: { onSetOutputPin: 'onSetOutputPin' }, klippyReady: options.klippy !== false,
      hasWait: w => waits.has(w), sendGcode: (cmd, wait) => sent.push([cmd, wait]),
      $children: options.broken ? [] : [{ $vnode: { componentOptions: { Ctor: Switch } } }] };
    el.__vue__ = view;
    row.__vue__ = { $props: { label: key }, $el: row };
    return { item, el, view };
  }
  output('output_pin beeper');
  const lamp = options.noLamp ? null : output('output_pin caselight');
  output('output_pin polar_cooler');
  const document = { body, createElement: t => new El(t), querySelectorAll: s => body.querySelectorAll(s), addEventListener() {} };
  const ctx = { document, window: {}, console: { warn: (...a) => warnings.push(a.join(' ')), log() {} },
    MutationObserver: class { constructor(f) { observers.push(f); } observe() {} }, setTimeout: f => { f(); return 1; } };
  vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
  const change = () => observers.forEach(f => f());
  const live = () => made.filter(v => !v.destroyed);
  const look = () => {
    const ours = body.querySelectorAll('.q2-spaghetti-switch');
    const one = live()[0], node = one ? one.draw() : null;
    const line = node && node.children[0], row = node && node.children[1];
    return { rows: ours.length, vms: live().length, destroyed: made.reduce((n, v) => n + v.destroyed, 0),
      underLamp: !!lamp && ours.length === 1 && lamp.el.nextElementSibling === ours[0],
      parentIsLamp: !!one && !!lamp && one.$parent === lamp.view,
      line: line ? [line.tag, line.data.staticClass] : null,
      isSwitch: !!row && row.tag === Switch, attrs: row ? row.data.attrs : null, key: row ? row.data.key : null };
  };
  const press = v => live()[0].draw().children[1].data.on.input(v);
  return { body, card, lamp, printer, sent, waits, warnings, change, look, press };
}
const out = {};
const p = page({});
out.start = p.look();
p.change(); p.change(); out.twice = p.look();
p.press(false); p.press(true); out.sent = p.sent;
p.waits.add('onSetOutputPinspaghetti'); out.busy = p.look().attrs.loading; p.waits.clear();
p.printer.q2_spaghetti = { available: 0, on: 0, n: 2 }; out.idle = p.look();
p.lamp.item.remove(); p.change(); out.left = p.look();
out.off = page({ status: { on: 0 } }).look();
out.light = page({ light: true }).look();
out.down = page({ klippy: false }).look();
out.noObject = page({ noObject: true }).look();
out.noLamp = page({ noLamp: true }).look();
const x = page({ broken: true }); x.change(); x.change();
out.broken = Object.assign(x.look(), { warnings: x.warnings.length });
console.log(JSON.stringify(out));
"""


class ModuleTest(unittest.TestCase):
    def test_the_script_comes_with_the_light_logic_and_is_added_before_fluidds_own(self):
        files = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))["files"]
        old, new = files["/home/qidi/fluidd/index.html"]["edits"][0]
        self.assertTrue(new.endswith(old))
        self.assertIn("./assets/q2-spaghetti-switch.js?v=", new)
        self.assertEqual(files["/home/qidi/fluidd/assets/q2-spaghetti-switch.js"], {"source": "files/q2-spaghetti-switch.js"})


@unittest.skipUnless(NODE, "needs node (GitHub's runners have it)")
class SwitchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        run = subprocess.run([NODE, "-e", PAGE, str(JS)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        if run.returncode:
            raise AssertionError("node failed: %s" % run.stderr.strip())
        cls.out = json.loads(run.stdout)

    def test_it_is_fluidds_own_switch_row_right_under_the_chamber_light(self):
        start = self.out["start"]
        self.assertEqual((start["rows"], start["underLamp"], start["isSwitch"], start["parentIsLamp"]), (1, True, True, True))
        self.assertEqual((start["attrs"]["label"], start["attrs"]["value"], start["attrs"]["disabled"]),
                         ("Spaghetti", True, False))
        self.assertEqual(start["line"], ["hr", "my-2 v-divider theme--dark"])     # Fluidd's line between two outputs
        self.assertEqual(self.out["light"]["line"][1], "my-2 v-divider theme--light")

    def test_one_row_only(self):
        self.assertEqual((self.out["twice"]["rows"], self.out["twice"]["vms"]), (1, 1))

    def test_a_press_sends_the_printers_switch_command(self):
        self.assertEqual(self.out["sent"], [["TWEAKED_SPAGHETTI VALUE=0", "onSetOutputPinspaghetti"],
                                            ["TWEAKED_SPAGHETTI VALUE=1", "onSetOutputPinspaghetti"]])
        self.assertTrue(self.out["busy"])

    def test_it_shows_what_the_printer_says_and_is_grey_where_it_cannot_be_used(self):
        self.assertFalse(self.out["off"]["attrs"]["value"])
        idle = self.out["idle"]
        self.assertEqual((idle["attrs"]["value"], idle["attrs"]["disabled"]), (False, True))
        self.assertNotEqual(idle["key"], self.out["start"]["key"])          # drawn anew: no half-pressed switch stays
        self.assertTrue(self.out["down"]["attrs"]["disabled"])

    def test_without_the_printers_object_or_the_light_there_is_nothing_to_see(self):
        self.assertIsNone(self.out["noObject"]["attrs"])
        self.assertEqual((self.out["noLamp"]["rows"], self.out["noLamp"]["vms"]), (0, 0))

    def test_leaving_the_page_removes_it(self):
        self.assertEqual((self.out["left"]["rows"], self.out["left"]["vms"]), (0, 0))

    def test_with_a_fluidd_it_does_not_fit_nothing_happens(self):
        got = self.out["broken"]
        self.assertEqual((got["rows"], got["warnings"]), (0, 1))


if __name__ == "__main__":
    unittest.main()
