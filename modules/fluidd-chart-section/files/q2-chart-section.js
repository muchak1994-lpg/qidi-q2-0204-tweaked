/* SPDX-License-Identifier: GPL-3.0-only
 * Q2 02.04 tweaked - Fluidd's temperature chart as a section of its own, under "Thermals", closed until its arrow is
 * pressed.
 *
 * The section is Fluidd's own collapsable card, taken from the running page (so the heading, the arrow and the folding
 * are the same as everywhere else), and in it Fluidd's own chart: the very one from "Thermals" is moved over, so there
 * is never a second one to keep drawing. While the section is closed the chart waits at its old place, out of sight.
 * Only when Fluidd has none ("Thermals" folded away: Fluidd then does not draw it) the section makes one of the same
 * kind. Fluidd's files are not changed. Whether the section is open is remembered in this browser; Fluidd's saved
 * dashboard layout is not touched. With a Fluidd this does not fit, nothing happens and the chart stays inside
 * "Thermals".
 */
(function () {
  'use strict';
  if (window.q2ChartSection) return;

  var KEY = 'q2-chart-open';
  var HOST = 'dashboard.temperature-card';
  var ICON = 'M16,11.78L20.24,4.45L21.97,5.45L16.74,14.5L10.23,10.75L5.46,19H22V21H2V3H4V17.54L9.5,8L16,11.78Z';
  var AWAY = 'q2-chart-elsewhere', NOLINE = 'q2-chart-noline';
  var state = null, sections = [], failed = [], pending = false;

  function remembered() {
    try { return window.localStorage.getItem(KEY) === '1'; } catch (e) { return false; }   // storage blocked: closed
  }
  function remember(open) {
    try { window.localStorage.setItem(KEY, open ? '1' : '0'); } catch (e) { /* not remembered */ }
  }
  function title(view) {
    var l = (view.$i18n && view.$i18n.locale) || navigator.language || 'en';
    return String(l).toLowerCase().indexOf('pl') === 0 ? 'Wykres temperatur' : 'Temperature chart';
  }
  function css() {
    if (document.getElementById('q2-chart-css')) return;
    var s = document.createElement('style');
    s.id = 'q2-chart-css';
    s.textContent =
      // out of sight and out of the way, but with its size: a chart squeezed to nothing warns at every new reading
      '.' + AWAY + '{position:absolute !important;top:0;left:0;width:100% !important;margin:0 !important;visibility:hidden;pointer-events:none}' +
      '.' + NOLINE + '{display:none !important}';
    document.head.appendChild(s);
  }

  // Fluidd's "Thermals" cards on the page, as Fluidd's own components
  function thermals() {
    var found = [];
    Array.prototype.forEach.call(document.querySelectorAll('.collapsable-card'), function (el) {
      // one element can belong to several components, and it names whichever of them was drawn last: look at all
      var view = el.__vue__;
      while (view && view.$parent && view.$parent.$el === el) view = view.$parent;
      var same = [view];
      while (same.length) {
        view = same.shift();
        if (!view || view.$el !== el) continue;
        if (view.$props && view.$props.layoutPath === HOST) { found.push(view); return; }
        Array.prototype.push.apply(same, view.$children);
      }
    });
    return found;
  }
  // not while the layout is being arranged, and not when the chart is switched off in Fluidd's own menu
  function wanted(card) {
    var config = card.$parent.$store.state.config;
    return !config.layoutMode && !!config.uiSettings.general.chartVisible && failed.indexOf(card) === -1;
  }
  // the same condition under which Fluidd draws its chart: before it, the chart has no data to start with
  function ready(store) {
    var s = store.state;
    return !!(s.socket.acceptingNotifications && s.socket.ready && s.charts.ready && store.getters['printer/getKlippyReady']);
  }

  function make(card) {
    var thermalCard = card.$parent;
    var Card = card.$vnode.componentOptions.Ctor;
    var Vue = Card;
    while (Vue.super) Vue = Vue.super;
    var Chart = thermalCard.$options.components.ThermalChart;
    if (!Chart) throw new Error('no chart component');
    if (!state) state = Vue.observable({ open: remembered() });
    // Fluidd keeps a card's folding in its saved layout, where this section has no place: it is kept here instead
    var Own = Card.extend({
      computed: {
        isCollapsed: {
          get: function () { return !state.open; },
          set: function (folded) { state.open = !folded; remember(state.open); }
        },
        _collapsable: function () { return true; },
        isEnabled: function () { return true; }
      }
    });
    // a chart of our own only while Fluidd has none: it does not draw one while "Thermals" is folded away
    var spare = Vue.observable({ needed: false });
    var view = new Vue({
      parent: thermalCard,
      render: function (h) {
        var own = spare.needed && state.open && ready(this.$store)
          ? [h(Chart, { ref: 'chart', props: { height: this.$vuetify.breakpoint.mobile ? '180px' : '260px' } })]
          : [];
        return h(Own, { staticClass: 'mb-2 mb-sm-4 q2-chart-card', props: { title: title(this), icon: ICON, collapsable: true } },
          [h('div', { staticClass: 'q2-chart-seat' }, own)]);
      }
    });
    view.$mount();
    view.q2spare = spare;
    view.$watch(function () { return state.open; }, function () { schedule(); });
    // a click on a sensor name reaches Fluidd's chart, which saves the choice: pass it on to the spare one
    view.$watch(function () { return this.$store.state.charts.selectedLegends; }, function (selected) {
      var chart = view.$refs.chart;
      if (chart && selected) chart.initialSelected = Object.assign({}, selected);
    }, { deep: true });
    return view;
  }

  // Fluidd's own chart: there is only this one. Open section: it sits in our card. Closed: it stays at home in
  // "Thermals", out of sight but with its size. The thin line above its place is not shown meanwhile.
  function place(section, ours) {
    var chart = section.card.$parent.$refs.thermalchart;
    var el = chart && chart.$el;
    var there = !!el && el.nodeType === 1;
    // Fluidd threw its chart away (it does when "Thermals" is folded): what was moved here would stay behind, dead
    if (section.moved && section.moved !== el) { if (section.moved.parentElement) section.moved.remove(); section.moved = null; }
    if (there) section.moved = el;
    if (section.view.q2spare.needed !== (ours && !there)) section.view.q2spare.needed = ours && !there;
    if (!there) return;
    var seat = section.view.$el.querySelector('.q2-chart-seat');
    if (el.parentElement && el.parentElement !== seat) {
      section.home = el.parentElement;
      var line = el.previousElementSibling;
      if (line && line.tagName === 'HR') section.line = line;
    }
    if (section.line) section.line.classList[ours ? 'add' : 'remove'](NOLINE);
    var move = ours && state.open && seat;
    if (move) { if (el.parentElement !== seat) seat.appendChild(el); }
    else if (seat && el.parentElement === seat && section.home) section.home.appendChild(el);
    el.classList[ours && !move ? 'add' : 'remove'](AWAY);
  }
  function take(section) {
    place(section, false);
    var el = section.view.$el;
    section.view.$destroy();
    if (el && el.parentElement) el.remove();
  }
  function sync() {
    var cards = thermals().filter(wanted);
    sections = sections.filter(function (section) {
      if (cards.indexOf(section.card) !== -1) return true;
      take(section);
      return false;
    });
    cards.forEach(function (card) {
      var section = sections.filter(function (s) { return s.card === card; })[0];
      if (!section) {
        try {
          css();
          section = { card: card, view: make(card) };
        } catch (e) {
          failed.push(card);
          console.warn('q2 chart section: the chart stays inside Thermals (' + e.message + ')');
          return;
        }
        sections.push(section);
      }
      var el = section.view.$el;
      if (!el || el.nodeType !== 1) return;              // not drawn: Fluidd's chart stays where it is
      if (card.$el.nextElementSibling !== el) card.$el.parentElement.insertBefore(el, card.$el.nextSibling);
      place(section, true);
    });
  }
  function schedule() {
    if (pending) return;
    pending = true;
    setTimeout(function () { pending = false; sync(); }, 100);
  }
  function start() {
    // at once, before the browser paints the page without it; after 20 changes in one go the timer takes over
    var quick = 0;
    new MutationObserver(function () {
      if (quick >= 20) { schedule(); return; }
      if (quick++ === 0) setTimeout(function () { quick = 0; }, 0);
      sync();
    }).observe(document.body, { childList: true, subtree: true });
    sync();
  }
  if (document.body) start();
  else document.addEventListener('DOMContentLoaded', start);

  window.q2ChartSection = { sync: sync };
})();
