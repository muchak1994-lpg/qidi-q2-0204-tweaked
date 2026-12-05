/* SPDX-License-Identifier: GPL-3.0-only
 * Q2 02.04 tweaked - the "Spaghetti" switch in Fluidd, right under the chamber light: the spaghetti detection of the
 * running print (printer.q2_spaghetti, TWEAKED_SPAGHETTI VALUE=0|1). Grey where it cannot be used: outside a print, or
 * with the detection switched off in the printer's settings.
 *
 * The row is Fluidd's own switch row, taken from the chamber light's in the running page, with Fluidd's line between
 * two outputs above it. Fluidd's files are not changed. With a Fluidd this does not fit, nothing happens.
 */
(function () {
  'use strict';
  if (window.q2SpaghettiSwitch) return;

  var LAMP = 'output_pin caselight';
  var rows = [], failed = [], pending = false;

  // the chamber light's rows on the page, as Fluidd's own components
  function lamps() {
    var found = [];
    Array.prototype.forEach.call(document.querySelectorAll('.v-input--switch'), function (el) {
      for (var up = el.parentElement, i = 0; up && i < 4; up = up.parentElement, i++) {
        var view = up.__vue__;
        if (view && view.$el === up && view.$props && view.$props.pin) {
          if (view.$props.pin.key === LAMP && found.indexOf(view) === -1 && failed.indexOf(view) === -1) found.push(view);
          return;
        }
      }
    });
    return found;
  }

  function make(lamp) {
    var Switch = lamp.$children[0].$vnode.componentOptions.Ctor;
    var Vue = Switch;
    while (Vue.super) Vue = Vue.super;
    var view = new Vue({
      parent: lamp,
      render: function (h) {
        var status = this.$store.state.printer.printer.q2_spaghetti;
        if (!status) return h('div', { staticClass: 'q2-spaghetti-switch' });
        var wait = lamp.$waits.onSetOutputPin + 'spaghetti';
        return h('div', { staticClass: 'q2-spaghetti-switch' }, [
          h('hr', { staticClass: 'my-2 v-divider theme--' + (this.$vuetify.theme.dark ? 'dark' : 'light') }),
          h(Switch, {
            // drawn anew when it turns usable or not, and after every use: a press that changed nothing must not stay
            key: 'q2-' + status.available + '-' + status.n,
            attrs: { label: 'Spaghetti', value: !!status.on, disabled: !lamp.klippyReady || !status.available,
                     loading: lamp.hasWait(wait) },
            on: { input: function (on) { lamp.sendGcode('TWEAKED_SPAGHETTI VALUE=' + (on ? 1 : 0), wait); } }
          })
        ]);
      }
    });
    view.$mount();
    return view;
  }

  function take(row) {
    var el = row.view.$el;
    row.view.$destroy();
    if (el && el.parentElement) el.remove();
  }
  function sync() {
    var found = lamps();
    rows = rows.filter(function (row) {
      if (found.indexOf(row.lamp) !== -1) return true;
      take(row);
      return false;
    });
    found.forEach(function (lamp) {
      var row = rows.filter(function (r) { return r.lamp === lamp; })[0];
      if (!row) {
        try {
          row = { lamp: lamp, view: make(lamp) };
        } catch (e) {
          failed.push(lamp);
          console.warn('q2 spaghetti switch: not shown (' + e.message + ')');
          return;
        }
        rows.push(row);
      }
      var el = row.view.$el;
      if (!el || el.nodeType !== 1) return;
      if (lamp.$el.nextElementSibling !== el) lamp.$el.parentElement.insertBefore(el, lamp.$el.nextSibling);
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

  window.q2SpaghettiSwitch = { sync: sync };
})();
