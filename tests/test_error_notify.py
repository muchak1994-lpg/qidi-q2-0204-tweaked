#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""A print that ends by an error sends one message: "Print error", the file's name, what happened and a picture of the
chamber, lit and given 5 s. q2_error_notify.py runs against a pretend Klipper.
"""
import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from test_notify_photo import Obj, Reactor  # noqa: E402

FILES = ROOT / "modules" / "phone-notifications" / "files"


class Rig:
    def __init__(self, photo=True):
        spec = importlib.util.spec_from_file_location("q2_error_notify", FILES / "q2_error_notify.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.reactor, self.sent, self.lit = Reactor(), [], []
        self.ps = {"state": "printing", "filename": "parts/hdd500.gcode", "message": ""}
        objects = {"print_stats": Obj(get_status=lambda t: dict(self.ps))}
        if photo:
            objects["q2_photo_light"] = Obj(light=lambda: self.lit.append(self.reactor.now))
        self.handlers = {}
        printer = Obj(get_reactor=lambda: self.reactor, lookup_object=lambda n, d=None: objects.get(n, d),
                      register_event_handler=self.handlers.__setitem__)
        self.extra = module.load_config(Obj(get_printer=lambda: printer))
        self.extra.popen = lambda args, **kw: self.sent.append(args) or Obj(poll=lambda: 0)

    def end(self, new, old="printing", message="Move out of range: 300.0 0.0 0.0"):
        self.ps["state"] = new
        self.handlers["print_stats:printer_stats_changed"](old, new)
        self.ps["message"] = message                  # QIDI sets the text after it has told everybody


class ErrorNotifyTest(unittest.TestCase):
    def test_one_message_with_name_reason_and_picture_after_the_light_had_its_time(self):
        for old in ("printing", "paused"):
            with self.subTest(old):
                rig = Rig()
                rig.end("error", old)
                rig.reactor.run(0.5)
                self.assertEqual((len(rig.lit), rig.sent), (1, []))
                rig.reactor.run(4)
                self.assertEqual(rig.sent, [])
                rig.reactor.run(2)
                (args,) = rig.sent
                self.assertEqual(args[2:4], ["Print error", "hdd500.gcode\nMove out of range: 300.0 0.0 0.0"])
                self.assertIn("--attach", args)
                self.assertIn("snapshot", args[args.index("--attach") + 1])
                rig.reactor.run(100)
                self.assertEqual(len(rig.sent), 1)

    def test_the_name_survives_the_printer_forgetting_it(self):
        rig = Rig()
        rig.end("error")
        rig.reactor.run(0.5)
        rig.ps.update(filename="", message="", state="standby")
        rig.reactor.run(6)
        self.assertEqual(rig.sent[0][3], "hdd500.gcode\nMove out of range: 300.0 0.0 0.0")

    def test_other_ends_are_not_its_business(self):
        for new in ("complete", "cancelled", "standby", "paused"):
            with self.subTest(new):
                rig = Rig()
                rig.end(new)
                rig.reactor.run(30)
                self.assertEqual(rig.sent, [])

    def test_without_the_photo_light_the_message_still_goes(self):
        rig = Rig(photo=False)
        rig.end("error")
        rig.reactor.run(0.5)
        rig.reactor.run(6)
        self.assertEqual(len(rig.sent), 1)

    def test_nothing_gets_out_to_klipper(self):
        rig = Rig()
        rig.extra.popen = None
        with self.assertLogs(level="ERROR"):
            rig.end("error")
            rig.reactor.run(0.5)
            rig.reactor.run(6)

    def test_the_module_ships_it(self):
        module = json.loads((FILES.parent / "module.json").read_text(encoding="utf-8"))
        self.assertIn("/home/qidi/klipper/klippy/extras/q2_error_notify.py", module["files"])
        self.assertRegex((FILES / "q2_notify.cfg").read_text(encoding="utf-8"), r"(?m)^\[q2_error_notify\]")


if __name__ == "__main__":
    unittest.main()
