/* SPDX-License-Identifier: GPL-3.0-only
 * Q2 02.04 tweaked - Fluidd's temperature chart as a section of its own, under "Thermals", closed until its arrow is
 * pressed.
 *
 * The section is made of Fluidd's own parts, taken from the running page: its collapsable card (so the heading, the
 * arrow and the folding are the same as everywhere else) and its temperature chart. Fluidd's files are not changed.
 * Fluidd's chart inside "Thermals" is kept out of sight while the section is there. Whether the section is open is
 * remembered in this browser; Fluidd's saved dashboard layout is not touched. With a Fluidd this does not fit, nothing
 * happens and the chart stays inside "Thermals".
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
      for (var view = el.__vue__, i = 0; view && i < 3; view = view.$parent, i++) {
        if (view.$el === el && view.$props && view.$props.layoutPath === HOST) { found.push(view); return; }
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
    var Chart = thermalCard.$options.components.ThermalChart;
    var Card = card.$vnode.componentOptions.Ctor;
    var Vue = Card;
    while (Vue.super) Vue = Vue.super;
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
    var view = new Vue({
      parent: thermalCard,
      render: function (h) {
        var chart = ready(this.$store)
          ? h(Chart, { ref: 'chart', props: { height: this.$vuetify.breakpoint.mobile ? '180px' : '260px' } })
          : null;
        return h(Own, { staticClass: 'mb-2 mb-sm-4 q2-chart-card', props: { title: title(this), icon: ICON, collapsable: true } },
          [h('div', [chart])]);
      }
    });
    view.$mount();
    // a click on a sensor name in "Thermals" tells Fluidd's chart, which saves the choice: pass it on to this one
    view.$watch(function () { return this.$store.state.charts.selectedLegends; }, function (selected) {
      var chart = view.$refs.chart;
      if (chart && selected) chart.initialSelected = Object.assign({}, selected);
    }, { deep: true });
    return view;
  }

  // Fluidd's own chart and the thin line above it
  function fold(card, away) {
    var chart = card.$el.querySelector('.chart');
    if (!chart) return;
    chart.classList[away ? 'add' : 'remove'](AWAY);
    var line = chart.previousElementSibling;
    if (line && line.tagName === 'HR') line.classList[away ? 'add' : 'remove'](NOLINE);
  }
  function take(section) {
    fold(section.card, false);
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
      fold(card, true);
    });
  }
  function schedule() {
    if (pending) return;
    pending = true;
    setTimeout(function () { pending = false; sync(); }, 100);
  }
  function start() {
    new MutationObserver(schedule).observe(document.body, { childList: true, subtree: true });
    sync();
  }
  if (document.body) start();
  else document.addEventListener('DOMContentLoaded', start);

  window.q2ChartSection = { sync: sync };
})();
