#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""fluidd-chart-section: Fluidd's temperature chart gets a section of its own under "Thermals", made of Fluidd's own
card and chart components, closed until its arrow is pressed. q2-chart-section.js is run with node against a pretend
page shaped like Fluidd's (Vue 2.7 components read on the author's printer on 3.12.2026). Skipped without node
(GitHub's runners have it).
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "modules" / "fluidd-chart-section"
JS = MODULE / "files" / "q2-chart-section.js"
NODE = shutil.which("node")

PAGE = r"""
const fs = require('fs'), vm = require('vm');
class El {
  constructor(tag, cls) { this.tagName = tag.toUpperCase(); this.nodeType = 1; this.children = []; this.parentElement = null;
    this.className = cls || ''; this.id = ''; this.textContent = ''; }
  appendChild(c) { return this.insertBefore(c, null); }
  insertBefore(c, ref) { c.remove(); const i = ref ? this.children.indexOf(ref) : this.children.length;
    this.children.splice(i, 0, c); c.parentElement = this; return c; }
  remove() { const p = this.parentElement; if (p) { p.children.splice(p.children.indexOf(this), 1); this.parentElement = null; } }
  sibling(step) { const p = this.parentElement; return p ? p.children[p.children.indexOf(this) + step] || null : null; }
  get previousElementSibling() { return this.sibling(-1); }
  get nextElementSibling() { return this.sibling(1); }
  get nextSibling() { return this.sibling(1); }
  has(c) { return this.className.split(' ').includes(c); }
  get classList() { const e = this; return { contains: c => e.has(c),
    add: c => { if (!e.has(c)) e.className = (e.className + ' ' + c).trim(); },
    remove: c => { e.className = e.className.split(' ').filter(x => x && x !== c).join(' '); } }; }
  all() { return this.children.reduce((a, c) => a.concat([c], c.all()), []); }
  querySelectorAll(s) { return this.all().filter(e => e.has(s.slice(1))); }
  querySelector(s) { return this.querySelectorAll(s)[0] || null; }
}
function page(options) {
  const body = new El('body'), head = new El('head'), observers = [], made = [], extended = [], warnings = [];
  const stored = Object.assign({}, options.stored || {});
  const store = { getters: { 'printer/getKlippyReady': options.klippy !== false }, state: {
    config: { layoutMode: false, uiSettings: { general: { chartVisible: options.chartVisible !== false } } },
    socket: { ready: true, acceptingNotifications: true }, charts: { ready: true, selectedLegends: { extruder: true } } } };
  function Vue(o) { this.options = o; this.$parent = o.parent; this.$store = o.parent.$store; this.$vuetify = o.parent.$vuetify;
    this.$i18n = o.parent.$i18n; this.$refs = {}; this.watchers = []; this.destroyed = 0; made.push(this); }
  Vue.observable = o => o;
  Vue.prototype.$mount = function () {
    const self = this;
    this.draw = () => { self.$refs = {}; self.vnode = self.options.render.call(self, function h(tag, data, children) {
      if (Array.isArray(data)) { children = data; data = {}; }
      if (data && data.ref) self.$refs[data.ref] = { initialSelected: null };
      return { tag, data: data || {}, children: children || [] };
    }); };
    this.draw();
    this.$el = new El('div', 'v-card collapsable-card q2-chart-card');
    this.$el.appendChild(new El('div', 'q2-chart-seat'));
    return this;
  };
  Vue.prototype.$watch = function (get, f) { this.watchers.push({ get, f }); };
  Vue.prototype.$destroy = function () { this.destroyed++; };
  function Section() {}                                   // Fluidd's collapsable card
  Section.super = Vue;
  Section.extend = o => { extended.push(o); if (options.broken) throw new Error('another Fluidd'); return { own: o }; };
  function ThermalChart() {}
  const temp = { $refs: {}, $store: store, $vuetify: { breakpoint: { mobile: !!options.mobile } }, $i18n: { locale: options.lang || 'pl' },
    $options: { components: { ThermalChart } } };
  const column = new El('div', 'list-group'), el = new El('div', 'v-card collapsable-card'), next = new El('div', 'v-card collapsable-card');
  const card = { $props: { layoutPath: 'dashboard.temperature-card' }, $parent: temp, $el: el, isEnabled: true,
    $vnode: { componentOptions: { Ctor: Section } } };
  el.__vue__ = { $props: {}, $el: el, $parent: card };      // Vuetify's card inside Fluidd's, on the same element
  next.__vue__ = { $props: { layoutPath: 'dashboard.console-card' }, $el: next, $parent: temp };
  let chart = null, line = null;
  if (!options.collapsed) {
    el.appendChild(new El('div', 'v-data-table temperature-table'));
    line = el.appendChild(new El('hr', 'v-divider'));
    chart = el.appendChild(new El('div', 'chart'));
    temp.$refs.thermalchart = { $el: chart };
  }
  if (options.wrapped) {                                  // the element names Fluidd's temperature card, around it
    card.$children = [el.__vue__];
    Object.assign(temp, { $el: el, $children: [card] });
    el.__vue__ = temp;
  }
  body.appendChild(column); column.appendChild(el); column.appendChild(next);
  const document = { body, head, createElement: t => new El(t), getElementById: id => head.all().find(e => e.id === id) || null,
    querySelectorAll: s => body.querySelectorAll(s), addEventListener() {} };
  const localStorage = options.noStore
    ? { getItem() { throw new Error('blocked'); }, setItem() { throw new Error('blocked'); } }
    : { getItem: k => k in stored ? stored[k] : null, setItem: (k, v) => { stored[k] = String(v); } };
  const ctx = { document, localStorage, window: { localStorage }, navigator: { language: 'en-GB' },
    console: { warn: (...a) => warnings.push(a.join(' ')), log() {} },
    MutationObserver: class { constructor(f) { observers.push(f); } observe() {} }, setTimeout: f => { f(); return 1; } };
  vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
  const change = () => observers.forEach(f => f());
  const live = () => made.filter(v => !v.destroyed);
  const look = () => {
    const ours = column.children.filter(e => e.has('q2-chart-card'));
    const one = live()[0];
    if (one) one.draw();
    const node = one && one.vnode, seat = one && one.$el.querySelector('.q2-chart-seat');
    const inner = node ? node.children[0].children[0] : null;
    return { sections: ours.length, vms: live().length, destroyed: made.reduce((n, v) => n + v.destroyed, 0),
      order: column.children.map(e => e === el ? 'thermals' : e === next ? 'next' : e.has('q2-chart-card') ? 'chart' : '?'),
      parentIsThermals: !!one && one.$parent === temp,
      title: node ? node.data.props.title : null, icon: node ? String(node.data.props.icon).slice(0, 1) : null,
      collapsable: node ? node.data.props.collapsable : null, layoutPath: node ? node.data.props.layoutPath || null : null,
      classes: node ? node.data.staticClass : null,
      chartTag: inner ? inner.tag.name : null, height: inner ? inner.data.props.height : null,
      hidden: !!chart && chart.has('q2-chart-elsewhere'), lineHidden: !!line && line.has('q2-chart-noline'),
      at: !chart || !chart.parentElement ? null : chart.parentElement === el ? 'thermals' : chart.parentElement === seat ? 'section' : '?' };
  };
  const own = () => extended[extended.length - 1].computed;
  const drop = () => { delete temp.$refs.thermalchart; };             // Fluidd destroys its chart, the element is ours to clear
  return { body, column, el, next, card, temp, chart, drop, store, stored, made, extended, warnings, change, look, own, live,
    css: () => head.all().map(e => e.textContent).join('') };
}
const out = {};
const p = page({});
out.start = p.look(); out.css = p.css();
out.closed = p.own().isCollapsed.get(); out.canFold = [p.own()._collapsable(), p.own().isEnabled()];
p.own().isCollapsed.set(false); out.opened = [p.own().isCollapsed.get(), Object.values(p.stored)];
p.own().isCollapsed.set(true); out.shut = [p.own().isCollapsed.get(), Object.values(p.stored)];
p.change(); p.change(); out.twice = p.look();
p.own().isCollapsed.set(false); p.change(); out.openLook = p.look();
const gone = p.chart; p.drop(); p.change(); p.change(); out.thrown = [p.look(), gone.parentElement === null];
const fresh = p.el.appendChild(new (p.chart.constructor)('div', 'chart')); p.temp.$refs.thermalchart = { $el: fresh }; p.change();
out.back = [p.look(), fresh.parentElement === p.live()[0].$el.querySelector('.q2-chart-seat')];
p.own().isCollapsed.set(true); p.change(); out.closedAgain = [fresh.has('q2-chart-elsewhere'), fresh.parentElement === p.el];
fresh.remove(); p.el.appendChild(gone); p.temp.$refs.thermalchart = { $el: gone }; p.change();
p.column.insertBefore(p.next, p.live()[0].$el); p.change(); out.moved = p.look();
const q = page({ collapsed: true, stored: { 'q2-chart-open': '1' } }); q.look();
const watcher = q.live()[0].watchers[1]; q.store.state.charts.selectedLegends = { extruder: false };
watcher.f(watcher.get.call(q.live()[0]));
const told = q.live()[0].$refs.chart.initialSelected;
out.legend = [told, told !== q.store.state.charts.selectedLegends];
p.store.state.config.layoutMode = true; p.change(); out.editing = p.look();
p.store.state.config.layoutMode = false; p.change(); out.edited = p.look();
p.store.state.config.uiSettings.general.chartVisible = false; p.change(); out.switchedOff = p.look();
p.store.state.config.uiSettings.general.chartVisible = true; p.change(); out.switchedOn = p.look();
p.el.remove(); p.change(); out.left = p.look();
out.off = page({ chartVisible: false }).look();
out.wrapped = page({ wrapped: true }).look();
out.mobile = page({ mobile: true, collapsed: true, stored: { 'q2-chart-open': '1' } }).look();
out.early = page({ klippy: false }).look();
out.collapsed = page({ collapsed: true }).look();
out.collapsedOpen = page({ collapsed: true, stored: { 'q2-chart-open': '1' } }).look();
out.openStart = page({ stored: { 'q2-chart-open': '1' } }).look();
const r = page({ stored: { 'q2-chart-open': '1' } }); out.remembered = r.own().isCollapsed.get();
const b = page({ noStore: true, lang: 'en' }); out.blocked = [b.look().title, b.own().isCollapsed.get()];
b.own().isCollapsed.set(false); out.blockedOpened = b.own().isCollapsed.get();
const x = page({ broken: true }); x.change(); x.change();
out.broken = Object.assign(x.look(), { tries: x.extended.length, warnings: x.warnings.length });
console.log(JSON.stringify(out));
"""


class ModuleTest(unittest.TestCase):
    def test_the_script_is_added_to_fluidds_page_before_fluidds_own(self):
        mod = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
        old, new = mod["files"]["/home/qidi/fluidd/index.html"]["edits"][0]
        self.assertTrue(new.endswith(old))
        self.assertIn("./assets/q2-chart-section.js?v=", new)
        self.assertEqual(mod["files"]["/home/qidi/fluidd/assets/q2-chart-section.js"], {"source": "files/q2-chart-section.js"})
        self.assertEqual(mod["group"], "Fluidd")


@unittest.skipUnless(NODE, "needs node (GitHub's runners have it)")
class ChartSectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        run = subprocess.run([NODE, "-e", PAGE, str(JS)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        if run.returncode:
            raise AssertionError("node failed: %s" % run.stderr.strip())
        cls.out = json.loads(run.stdout)

    def test_it_is_a_card_of_its_own_right_under_thermals(self):
        start = self.out["start"]
        self.assertEqual((start["sections"], start["order"]), (1, ["thermals", "chart", "next"]))
        self.assertEqual((start["title"], start["icon"], start["collapsable"]), ("Wykres temperatur", "M", True))
        self.assertEqual(start["classes"].split()[:2], ["mb-2", "mb-sm-4"])      # Fluidd's own space between cards
        self.assertTrue(start["parentIsThermals"])                              # so it has Fluidd's store, theme, words
        self.assertIsNone(start["layoutPath"])                                  # Fluidd's saved layout is not touched

    def test_it_holds_fluidds_own_chart_moved_over_and_never_a_second_one(self):
        start = self.out["start"]                                              # closed: the chart waits at home, unseen
        self.assertEqual((start["at"], start["hidden"], start["lineHidden"], start["chartTag"]), ("thermals", True, True, None))
        for got in (self.out["openStart"], self.out["openLook"]):              # open: Fluidd's one chart is in it
            self.assertEqual((got["at"], got["hidden"], got["chartTag"]), ("section", False, None))
        self.assertIsNone(self.out["early"]["chartTag"])

    def test_with_thermals_folded_it_makes_a_chart_and_gives_way_to_fluidds_own(self):
        thrown, cleared = self.out["thrown"]
        self.assertEqual((thrown["chartTag"], thrown["height"], cleared), ("ThermalChart", "260px", True))
        back, moved = self.out["back"]
        self.assertEqual((back["chartTag"], moved), (None, True))
        self.assertEqual(self.out["closedAgain"], [True, True])

    def test_fluidds_copy_is_out_of_sight_but_keeps_its_size(self):
        """3.12.2026, the author's printer: squeezed to height 0, Fluidd's chart logged "Dom has no width or height"
        about once a second."""
        css = self.out["css"].replace(" ", "")
        rule = css.split(".q2-chart-elsewhere{", 1)[1].split("}", 1)[0]
        self.assertIn("position:absolute!important", rule)
        self.assertIn("visibility:hidden", rule)
        self.assertIn("width:100%!important", rule)
        self.assertNotIn("height:0", rule)
        self.assertNotIn("display:none", rule)

    def test_it_starts_closed_and_only_the_cards_own_arrow_opens_it(self):
        """The heading is Fluidd's: no handler of ours on the title, no style of ours on the heading."""
        self.assertTrue(self.out["closed"])
        self.assertEqual(self.out["canFold"], [True, True])
        self.assertEqual(self.out["opened"], [False, ["1"]])
        self.assertEqual(self.out["shut"], [True, ["0"]])
        self.assertFalse(self.out["remembered"])
        source = JS.read_text(encoding="utf-8")
        self.assertNotIn("addEventListener('click'", source)
        self.assertNotIn("font", self.out["css"])

    def test_it_is_found_when_the_element_names_an_outer_component(self):
        """5.12.2026, a pretend printer: after a visit to another page the element of "Thermals" named the component
        around the card, and the section did not come back until the page was reloaded."""
        got = self.out["wrapped"]
        self.assertEqual((got["sections"], got["order"], got["hidden"]), (1, ["thermals", "chart", "next"], True))

    def test_one_section_only_and_it_stays_under_thermals(self):
        self.assertEqual((self.out["twice"]["sections"], self.out["twice"]["vms"]), (1, 1))
        self.assertEqual(self.out["moved"]["order"], ["thermals", "chart", "next"])

    def test_it_is_there_when_thermals_itself_is_folded(self):
        self.assertEqual((self.out["collapsed"]["sections"], self.out["collapsed"]["chartTag"]), (1, None))
        got = self.out["collapsedOpen"]
        self.assertEqual((got["sections"], got["chartTag"]), (1, "ThermalChart"))
        self.assertEqual((self.out["mobile"]["sections"], self.out["mobile"]["height"]), (1, "180px"))

    def test_a_click_on_a_sensor_name_reaches_this_chart_too(self):
        self.assertEqual(self.out["legend"], [{"extruder": False}, True])

    def test_arranging_the_layout_or_switching_the_chart_off_takes_it_away(self):
        for step in ("editing", "switchedOff"):
            got = self.out[step]
            self.assertEqual((got["sections"], got["vms"], got["hidden"], got["lineHidden"]), (0, 0, False, False), step)
        for step in ("edited", "switchedOn"):
            self.assertEqual((self.out[step]["sections"], self.out[step]["hidden"]), (1, True), step)
        self.assertEqual(self.out["off"]["sections"], 0)

    def test_leaving_the_page_removes_it(self):
        self.assertEqual((self.out["left"]["sections"], self.out["left"]["vms"]), (0, 0))

    def test_a_browser_without_storage_still_works_and_english_is_the_fallback(self):
        self.assertEqual(self.out["blocked"], ["Temperature chart", True])
        self.assertFalse(self.out["blockedOpened"])

    def test_with_a_fluidd_it_does_not_fit_the_chart_stays_where_it_was(self):
        got = self.out["broken"]
        self.assertEqual((got["sections"], got["hidden"], got["lineHidden"]), (0, False, False))
        self.assertEqual((got["tries"], got["warnings"]), (1, 1))


if __name__ == "__main__":
    unittest.main()
