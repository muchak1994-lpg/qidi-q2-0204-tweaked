#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""Fluidd's console filters of this project: merging them into the saved list. Used by the installer, and on the printer
by update-notice (the update from Fluidd does not run actions of modules without files). Python 3.9, standard library only.
"""
import json


def merged(current, wanted):
    """Fluidd's saved console filters plus the `wanted` ones ({"id", "name", "value", optionally "type" - "contains" if not
    named}; on), or None when nothing has to change.

    A filter with the same id keeps its on/off state; its label is refreshed, and a value we ourselves shipped before
    (listed as "was") becomes the current value and type. A value the user wrote stays. "merged" ([{"id", "values"}])
    names filters we shipped separately and now cover with this one: they go away (unless the user rewrote them), and the
    one that remains is off only when every one of them was off. The user's own filters keep their place; a saved value
    that is not a list of filters is replaced."""
    try:
        saved = json.loads(current) if current else []
    except ValueError:
        saved = []
    filters = [dict(f) for f in saved if isinstance(f, dict)] if isinstance(saved, list) else []
    by_id = {w["id"]: w for w in wanted}
    for f in filters:
        w = by_id.get(f.get("id"))
        if w is None:
            continue
        f["name"] = w["name"]
        if f.get("value") in w.get("was", []):
            f["value"], f["type"] = w["value"], w.get("type", "contains")
    for w in wanted:
        keeper = next((f for f in filters if f.get("id") == w["id"]), None)
        if keeper is not None and keeper.get("value") != w["value"]:
            continue  # rewritten by the user: it does not cover the others
        gone = [f for m in w.get("merged", []) for f in filters
                if f.get("id") == m["id"] and f.get("value") in m["values"]]
        if not gone:
            continue
        on = any(f.get("enabled") for f in gone + ([keeper] if keeper else []))
        filters = [f for f in filters if f not in gone]
        if keeper is None:
            keeper = {"id": w["id"], "enabled": on, "name": w["name"], "type": w.get("type", "contains"),
                      "value": w["value"]}
            filters.append(keeper)
        keeper["enabled"] = on
    have = {f.get("id") for f in filters}
    filters += [{"id": w["id"], "enabled": True, "name": w["name"], "type": w.get("type", "contains"),
                 "value": w["value"]} for w in wanted if w["id"] not in have]
    return None if filters == saved else filters


def outdated(saved, wanted):
    """True when the saved list still holds a filter of ours as an earlier release shipped it, so that merged() has
    something of an older release to replace. A printer that never had our filters, one that has today's, and filters
    the user rewrote all answer False."""
    if not isinstance(saved, list):
        return False
    have = {f.get("id"): f for f in saved if isinstance(f, dict)}
    for w in wanted:
        keeper = have.get(w["id"])
        if keeper is not None and keeper.get("value") in w.get("was", []):
            return True
        if keeper is None or keeper.get("value") == w["value"]:  # not rewritten: it covers the ones merged into it
            if any(m["id"] in have and have[m["id"]].get("value") in m["values"] for m in w.get("merged", [])):
                return True
    return False
