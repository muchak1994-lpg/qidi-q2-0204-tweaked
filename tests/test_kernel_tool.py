#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 03.02 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""tools/kernel.py against a stand-in printer (no real printer, no SSH): checks, backups, writes, read-back, rollback.

Run:  python tests/test_kernel_tool.py
"""
import contextlib
import hashlib
import inspect
import io
import json
import re
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import install  # noqa: E402
import kernel as k  # noqa: E402

REAL_BYTES, REAL_SHA = k.IMAGE_BYTES, k.IMAGE_SHA256
TEST_IMAGE = bytes((i * 7 + 3) % 251 for i in range(2 * 1048576 + 4096))   # a stand-in "v6 image"
FACTORY = "#1 SMP PREEMPT Thu Feb 27 14:22:34 CST 2025"
V6 = "#1 SMP PREEMPT Tue Nov 24 15:31:11 UTC 2026"


class Stream:
    def __init__(self, printer, command):
        self.printer, self.command, self.data, self.closed = printer, command, b"", False
        self.channel = self

    def write(self, data):
        self.data += data

    def flush(self):
        pass

    def shutdown_write(self):
        self.closed = True

    def read(self):
        return b""

    def recv_exit_status(self):
        return self.printer.finish_write(self)


class FakePrinter:
    """Partitions as bytearrays; answers only the commands tools/kernel.py is allowed to send, and records all of them."""
    MISC_SIZE = 1048576

    def __init__(self, firmware="01.01.02.04", state="standby", heater=0, recovery_size=4 * 1048576, flag=False,
                 recovery=None, boot=b"BOOT-FACTORY" * 100):
        self.parts = {"recovery": bytearray(recovery if recovery is not None else b"OLD-RECOVERY" * 1000),
                      "misc": bytearray(self.MISC_SIZE), "boot": bytearray(boot)}
        self.parts["recovery"] += bytes(recovery_size - len(self.parts["recovery"]))
        if flag:
            self.parts["misc"][k.FLAG_OFFSET:k.FLAG_OFFSET + 32] = k.FLAG
        self.firmware, self.state, self.heater = firmware, state, heater
        self.commands, self.writes, self.rebooted = [], [], False
        self.corrupt_write = False       # the "disk" stores something else than was sent
        self.corrupt_flag = False
        self.client = None
        self.uname = FACTORY
        self.uptime = 100000.0

    # -- what SSHPrinter offers
    def read(self, path):
        if path == install.MANIFEST:
            return json.dumps({"firmware_version": self.firmware}).encode()
        return None

    def http_json(self, url):
        return {"result": {"status": {"print_stats": {"state": self.state}, "extruder": {"target": self.heater},
                                      "heater_bed": {"target": 0},
                                      "idle_timeout": {"state": "Ready"}, "virtual_sdcard": {"is_active": False},
                                      "multi_color_controller": {}, "heaters": {"available_heaters": []}}}}

    def _name(self, command):
        m = re.search(r"/dev/disk/by-partlabel/(\w+)", command)
        assert m, "no by-partlabel path in: " + command
        assert "mmcblk" not in command
        return m.group(1)

    def _run(self, command, sudo=False, check=True, raw=False):
        self.commands.append(command)
        assert "mmcblk" not in command, command
        if command.startswith("uname -v"):
            return (self.uname + "\n").encode()
        if command.startswith("cat /proc/uptime"):
            return ("%f 0\n" % self.uptime).encode()
        if command.startswith("reboot"):
            self.rebooted = True
            return b""
        if command.startswith("blockdev --getsize64"):
            return ("%d\n" % len(self.parts[self._name(command)])).encode()
        if command.startswith("dd if="):
            name = self._name(command)
            count = int(re.search(r"count=(\d+)", command).group(1))
            assert "bs=1M" in command and "iflag=direct" in command
            return bytes(self.parts[name][:count * 1048576])
        if command.startswith("printf"):   # the flag write: printf '<octal>' | dd of=... bs=32 seek=512 count=1 ...
            name = self._name(command)
            self.writes.append(name)
            octal = re.search(r"printf '([^']*)'", command).group(1)
            data = bytes(int(x, 8) for x in octal.split("\\")[1:])
            seek, bs = int(re.search(r"seek=(\d+)", command).group(1)), int(re.search(r"bs=(\d+)", command).group(1))
            assert bs * seek == 16384 and len(data) == 32 and name == "misc"
            if not self.corrupt_flag:
                self.parts[name][seek * bs:seek * bs + len(data)] = data
            return b""
        raise AssertionError("unexpected command: " + command)

    def _sudo_start(self, command):
        self.commands.append(command)
        s = Stream(self, command)
        return s, s, s

    def finish_write(self, stream):
        m = re.fullmatch(r"dd of=/dev/disk/by-partlabel/(\w+) bs=1M iflag=fullblock conv=fsync status=none", stream.command)
        assert m, "unexpected streamed command: " + stream.command
        name = m.group(1)
        self.writes.append(name)
        data = stream.data
        if self.corrupt_write:
            data = data[:100] + b"\xff" + data[101:]
        self.parts[name][:len(data)] = data
        return 0

    def close(self):
        pass

    # -- U-Boot stand-in: the flag decides what starts
    def after_reboot(self):
        q = FakePrinter(self.firmware)
        q.parts = self.parts
        flagged = bytes(self.parts["misc"][k.FLAG_OFFSET:k.FLAG_OFFSET + 32]) == k.FLAG
        q.uname = V6 if flagged else FACTORY
        q.uptime = 30.0
        return q


class Base(unittest.TestCase):
    def setUp(self):
        k.IMAGE_BYTES = len(TEST_IMAGE)
        k.IMAGE_SHA256 = hashlib.sha256(TEST_IMAGE).hexdigest()
        self._real_stock = dict(k.BOOT_STOCK)   # the fake's 'boot' counts as the factory one
        k.BOOT_STOCK["02.04"] = hashlib.sha256(b"BOOT-FACTORY" * 100).hexdigest()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.out = io.StringIO()
        self._redirect = contextlib.redirect_stdout(self.out)
        self._redirect.__enter__()

    def tearDown(self):
        self._redirect.__exit__(None, None, None)
        k.IMAGE_BYTES, k.IMAGE_SHA256 = REAL_BYTES, REAL_SHA
        k.BOOT_STOCK.clear()
        k.BOOT_STOCK.update(self._real_stock)
        self.tmp.cleanup()

    def printer(self, **kw):
        return FakePrinter(**kw)

    def ready(self, **kw):  # recovery already holds the image
        return FakePrinter(recovery=TEST_IMAGE, **kw)


class ImageTests(Base):
    def test_wrong_content_is_refused(self):
        path = self.dir / "x.img"
        path.write_bytes(TEST_IMAGE[:-1] + b"\x00")
        with self.assertRaises(k.KernelError) as cm:
            k.check_image(path)
        self.assertIn("not the known v6 image", str(cm.exception))

    def test_wrong_size_and_missing_file_are_refused(self):
        path = self.dir / "short.img"
        path.write_bytes(TEST_IMAGE[:100])
        with self.assertRaises(k.KernelError):
            k.check_image(path)
        with self.assertRaises(k.KernelError):
            k.check_image(self.dir / "nothing.img")

    def test_the_right_file_is_accepted(self):
        path = self.dir / "ok.img"
        path.write_bytes(TEST_IMAGE)
        self.assertEqual(k.check_image(path), TEST_IMAGE)

    def test_flash_refuses_wrong_bytes_before_touching_the_printer(self):
        p = self.printer()
        with self.assertRaises(k.KernelError):
            k.flash(p, TEST_IMAGE[:-1] + b"\x01", backup_dir=self.dir)
        self.assertEqual(p.commands, [])

    def test_constants_describe_the_known_image(self):
        self.assertEqual((REAL_BYTES, REAL_SHA), (7434240, "3e93730394cf94a2d7abef59a302912ee352d3ec0e9512ae95d6ada53a9df8ae"))
        real = Path(r"C:\Users\Public\q2-kernel\test-images\boot_v6.img")
        if real.is_file():  # only on the author's PC
            data = real.read_bytes()
            self.assertEqual((len(data), hashlib.sha256(data).hexdigest()), (REAL_BYTES, REAL_SHA))


class RefusalTests(Base):
    def test_refuses_while_printing_paused_or_heating(self):
        for kw in ({"state": "printing"}, {"state": "paused"}, {"heater": 60}):
            with self.subTest(kw=kw):
                p = self.printer(**kw)
                with self.assertRaises(install.PrinterBusy):
                    k.flash(p, TEST_IMAGE, backup_dir=self.dir)
                self.assertEqual(p.writes, [])
                self.assertEqual(p.parts["recovery"][:12], b"OLD-RECOVERY")
                with self.assertRaises(install.PrinterBusy):
                    k.set_flag(p, backup_dir=self.dir)
                self.assertEqual(p.writes, [])

    def test_refuses_unknown_firmware(self):
        for fw in ("01.01.03.02", "01.01.01.01"):
            p = self.printer(firmware=fw)
            with self.assertRaises(k.KernelError):
                k.flash(p, TEST_IMAGE, backup_dir=self.dir)
            self.assertEqual(p.writes, [])

    def test_flash_refused_while_the_flag_is_set(self):
        p = self.printer(flag=True)
        with self.assertRaises(k.KernelError) as cm:
            k.flash(p, TEST_IMAGE, backup_dir=self.dir)
        self.assertIn("clear-flag", str(cm.exception))
        self.assertEqual(p.writes, [])

    def test_flash_refused_when_the_partition_is_too_small(self):
        p = self.printer(recovery_size=1048576)
        with self.assertRaises(k.KernelError):
            k.flash(p, TEST_IMAGE, backup_dir=self.dir)

    def test_flag_refused_when_recovery_is_not_our_image(self):
        p = self.printer()
        with self.assertRaises(k.KernelError) as cm:
            k.set_flag(p, backup_dir=self.dir)
        self.assertIn("v6 image", str(cm.exception))
        self.assertEqual(p.writes, [])

    def test_flag_refused_when_already_set_for_a_different_image(self):
        p = self.printer(flag=True)  # recovery holds something else
        with self.assertRaises(k.KernelError) as cm:
            k.set_flag(p, backup_dir=self.dir)
        self.assertIn("another image", str(cm.exception))
        self.assertEqual(p.writes, [])

    def test_flag_refused_when_boot_is_not_factory_on_0204(self):
        p = self.ready(boot=b"SOMETHING ELSE")
        with self.assertRaises(k.KernelError) as cm:
            k.set_flag(p, backup_dir=self.dir)
        self.assertIn("'boot' is not the factory", str(cm.exception))

    def test_flag_refused_when_misc_holds_other_data(self):
        p = self.ready()
        p.parts["misc"][100] = 7
        with self.assertRaises(k.KernelError):
            k.set_flag(p, backup_dir=self.dir)
        p = self.ready()
        p.parts["misc"][k.FLAG_OFFSET] = ord("x")
        with self.assertRaises(k.KernelError):
            k.set_flag(p, backup_dir=self.dir)
        self.assertEqual(p.writes, [])


class FlashTests(Base):
    def test_flash_writes_only_recovery_by_partlabel_and_reads_it_back(self):
        p = self.printer()
        k.flash(p, TEST_IMAGE, backup_dir=self.dir)
        self.assertEqual(set(p.writes), {"recovery"})
        self.assertEqual(bytes(p.parts["recovery"][:len(TEST_IMAGE)]), TEST_IMAGE)
        self.assertEqual(bytes(p.parts["misc"]), bytes(p.MISC_SIZE))       # the flag was NOT set
        for c in p.commands:
            self.assertNotIn("mmcblk", c)
            if " of=" in c:
                self.assertIn("of=/dev/disk/by-partlabel/", c)
        self.assertIn("of=/dev/disk/by-partlabel/recovery", " ".join(p.commands))

    def test_backup_of_the_old_recovery_and_misc_is_made_before_the_first_write(self):
        p = self.printer()
        first_write = []
        original = p.finish_write

        def spy(stream):
            first_write.append(sorted(f.name for f in self.dir.iterdir()))
            return original(stream)
        p.finish_write = spy
        old = bytes(p.parts["recovery"])
        k.flash(p, TEST_IMAGE, backup_dir=self.dir)
        files = first_write[0]
        self.assertTrue(any(f.startswith("recovery-backup-") for f in files), files)
        self.assertTrue(any(f.startswith("misc-backup-") for f in files), files)
        saved = next(self.dir.glob("recovery-backup-*.img")).read_bytes()
        self.assertEqual(saved, old)
        sums = next(self.dir.glob("SHA256SUMS-*.txt")).read_text()
        self.assertIn(hashlib.sha256(old).hexdigest(), sums)

    def test_read_back_mismatch_aborts_and_does_not_set_the_flag(self):
        p = self.printer()
        p.corrupt_write = True
        with self.assertRaises(k.KernelError) as cm:
            k.flash(p, TEST_IMAGE, backup_dir=self.dir)
        self.assertIn("READ BACK DOES NOT MATCH", str(cm.exception))
        self.assertEqual(bytes(p.parts["misc"]), bytes(p.MISC_SIZE))
        with self.assertRaises(k.KernelError):   # and the flag cannot be set on a bad recovery
            k.set_flag(p, backup_dir=self.dir)

    def test_flash_again_is_a_no_op_when_recovery_already_holds_the_image(self):
        p = self.ready()
        k.flash(p, TEST_IMAGE, backup_dir=self.dir)
        self.assertEqual(p.writes, [])

    def test_without_yes_nothing_is_written(self):
        p = self.printer()
        k.flash(p, TEST_IMAGE, backup_dir=self.dir, yes=False)
        self.assertEqual(p.writes, [])
        self.assertEqual(list(self.dir.iterdir()), [])
        self.assertIn("Nothing written", self.out.getvalue())

    def test_set_flag_writes_32_bytes_at_16384_and_clear_restores_everything(self):
        p = self.ready()
        before = bytes(p.parts["misc"])
        k.set_flag(p, backup_dir=self.dir)
        after = bytes(p.parts["misc"])
        self.assertEqual(after[16384:16384 + 32], b"boot-recovery".ljust(32, b"\0"))
        self.assertEqual(after[:16384], before[:16384])
        self.assertEqual(after[16416:], before[16416:])
        self.assertEqual(set(p.writes), {"misc"})
        self.assertIn("does NOT return", self.out.getvalue())
        self.assertTrue(list(self.dir.glob("misc-backup-*.img")))
        k.clear_flag(p, backup_dir=self.dir)
        self.assertEqual(bytes(p.parts["misc"]), before)
        self.assertEqual(p.parts["recovery"][:len(TEST_IMAGE)], TEST_IMAGE)   # recovery untouched

    def test_flag_read_back_mismatch_is_reported(self):
        p = self.ready()
        p.corrupt_flag = True
        with self.assertRaises(k.KernelError) as cm:
            k.set_flag(p, backup_dir=self.dir)
        self.assertIn("READ BACK DOES NOT MATCH", str(cm.exception))

    def test_set_flag_twice_is_a_no_op(self):
        p = self.ready()
        k.set_flag(p, backup_dir=self.dir)
        n = len(p.writes)
        k.set_flag(p, backup_dir=self.dir)
        self.assertEqual(len(p.writes), n)

    def test_clear_flag_needs_no_klipper_and_works_while_busy(self):
        p = self.ready()
        k.set_flag(p, backup_dir=self.dir)

        def dead(url):
            raise install.InstallError("moonraker is dead")
        p.http_json = dead
        k.clear_flag(p, backup_dir=self.dir)
        self.assertEqual(bytes(p.parts["misc"][16384:16416]), bytes(32))

    def test_clear_flag_still_works_if_the_backup_fails(self):
        p = self.ready()
        k.set_flag(p, backup_dir=self.dir)
        blocker = self.dir / "blocked"
        blocker.write_text("a file, so a folder cannot be made there")
        k.clear_flag(p, backup_dir=blocker)
        self.assertEqual(bytes(p.parts["misc"][16384:16416]), bytes(32))

    def test_clear_refuses_to_write_over_unknown_bytes(self):
        p = self.ready()
        p.parts["misc"][16384:16394] = b"somethingx"
        with self.assertRaises(k.KernelError):
            k.clear_flag(p, backup_dir=self.dir)
        self.assertEqual(p.writes, [])

    def test_only_the_flag_or_zeros_can_be_written_and_only_to_known_partitions(self):
        with self.assertRaises(ValueError):
            k.flag_write_command(b"bootonce-bootloader".ljust(32, b"\0"))
        with self.assertRaises(k.KernelError):
            k.flag_write_command(k.FLAG, device="/dev/mmcblk1p4")
        with self.assertRaises(k.KernelError):
            k.flag_write_command(k.FLAG, device="/dev/disk/by-partlabel/boot")
        with self.assertRaises(k.KernelError):
            k.read_part(self.printer(), "/dev/mmcblk0p4")
        self.assertIn("of=/dev/disk/by-partlabel/recovery", k.image_write_command())

    def test_units(self):
        self.assertEqual((k.FLAG_OFFSET, k.FLAG_SECTOR_IN_MISC, k.MISC_DISK_SECTOR, k.FLAG_DISK_SECTOR),
                         (16384, 32, 0x4000, 0x4020))
        self.assertIn("seek=512", k.flag_write_command(k.FLAG))      # 512 * 32 bytes = 16384
        text = k.rescue_text()
        for needle in ("0x00004000", "0x4020", "misc-zera.img", "1048576", "byte 16384", "sector 32"):
            self.assertIn(needle, text)


class ZeroFileTest(Base):
    def test_make_file(self):
        path = self.dir / "misc-zera.img"
        k.make_zero_file(path)
        self.assertEqual(path.read_bytes(), bytes(1048576))


class Fireware0304Tests(Base):
    def test_0304_needs_the_typed_phrase(self):
        p = self.printer(firmware="01.01.03.04")
        for answer in ("", "yes", "y"):
            with self.assertRaises(k.KernelError):
                k.flash(p, TEST_IMAGE, read=lambda _q, a=answer: a, backup_dir=self.dir)
        with self.assertRaises(k.KernelError):
            k.flash(p, TEST_IMAGE, read=lambda _q: (_ for _ in ()).throw(EOFError()), backup_dir=self.dir)
        self.assertEqual(p.writes, [])
        self.assertIn("NOT confirmed", self.out.getvalue())

    def test_0304_goes_on_with_the_phrase_or_the_flag(self):
        p = self.printer(firmware="01.01.03.04")
        k.flash(p, TEST_IMAGE, read=lambda _q: k.ACCEPT_PHRASE, backup_dir=self.dir)
        self.assertEqual(set(p.writes), {"recovery"})
        p = self.printer(firmware="01.01.03.04", recovery=TEST_IMAGE)
        k.set_flag(p, read=lambda _q: "", acked_0304=True, backup_dir=self.dir)
        self.assertEqual(set(p.writes), {"misc"})

    def test_0204_asks_nothing_extra(self):
        p = self.printer()
        k.flash(p, TEST_IMAGE, read=lambda _q: self.fail("asked"), backup_dir=self.dir)

    def test_0304_boot_sum_is_reported_not_checked(self):
        p = self.ready(firmware="01.01.03.04")
        k.set_flag(p, acked_0304=True, backup_dir=self.dir)  # boot differs from the 02.04 sum: no refusal here
        self.assertIn("not known", self.out.getvalue())


class RestartTests(Base):
    def clock(self):
        t = [0.0]

        def now():
            return t[0]

        def sleep(s):
            t[0] += s
        return now, sleep

    def test_comes_back_on_v6(self):
        p = self.ready()
        p.parts["misc"][16384:16416] = k.FLAG
        now, sleep = self.clock()
        q = k.reboot_and_check(p, True, connect=lambda: p.after_reboot(), sleep=sleep, clock=now)
        self.assertTrue(p.rebooted)
        self.assertIn("OK: the printer runs the v6 kernel", self.out.getvalue())
        self.assertIsNotNone(q)

    def test_factory_kernel_after_restart_is_reported(self):
        p = self.ready()
        now, sleep = self.clock()
        k.reboot_and_check(p, True, connect=lambda: p.after_reboot(), sleep=sleep, clock=now)
        self.assertIn("FACTORY kernel", self.out.getvalue())

    def test_no_answer_prints_the_maskrom_instruction(self):
        p = self.ready()
        now, sleep = self.clock()

        def never():
            raise OSError("no route")
        q = k.reboot_and_check(p, True, connect=never, timeout=60, sleep=sleep, clock=now)
        self.assertIsNone(q)
        text = self.out.getvalue()
        self.assertIn("DID NOT COME BACK", text)
        self.assertIn("0x00004000", text)
        self.assertIn("misc-zera.img", text)

    def test_the_old_system_still_shutting_down_is_not_taken_for_the_new_one(self):
        p = self.ready()
        p.parts["misc"][16384:16416] = k.FLAG
        now, sleep = self.clock()
        answers = [p]  # first the old system (uptime 100000 s), then the restarted one
        calls = []

        def connect():
            calls.append(1)
            return answers[0] if len(calls) == 1 else p.after_reboot()
        k.reboot_and_check(p, True, connect=connect, sleep=sleep, clock=now)
        self.assertGreaterEqual(len(calls), 2)
        self.assertIn("v6 kernel", self.out.getvalue())

    def test_rollback_clears_the_flag_restarts_and_checks_the_factory_kernel(self):
        p = self.ready()
        k.set_flag(p, backup_dir=self.dir)
        now, sleep = self.clock()
        k.rollback(p, True, self.dir, connect=lambda: p.after_reboot(), sleep=sleep, clock=now)
        self.assertEqual(bytes(p.parts["misc"][16384:16416]), bytes(32))
        self.assertIn("back on the factory kernel", self.out.getvalue())

    def test_rollback_works_with_klipper_dead(self):
        p = self.ready()
        k.set_flag(p, backup_dir=self.dir)

        def dead(url):
            raise install.InstallError("dead")
        p.http_json = dead
        now, sleep = self.clock()
        with mock.patch.object(install.time, "sleep", lambda s: None):   # check_idle waits for Klipper
            k.rollback(p, True, self.dir, read=lambda _q: "y", connect=lambda: p.after_reboot(), sleep=sleep, clock=now)
        self.assertEqual(bytes(p.parts["misc"][16384:16416]), bytes(32))
        self.assertTrue(p.rebooted)


class OfferTests(Base):
    def setUp(self):
        super().setUp()
        self.image = self.dir / "boot_v6.img"
        self.image.write_bytes(TEST_IMAGE)

    def test_no_does_nothing(self):
        p = self.printer()
        k.offer(p, "no")
        self.assertEqual(p.commands, [])

    def test_errors_are_messages_never_exceptions(self):
        class Broken:
            def __getattr__(self, name):
                raise RuntimeError("boom")

            def read(self, path):
                raise RuntimeError("boom")

            def _run(self, *a, **kw):
                raise RuntimeError("boom")
        k.offer(Broken(), "yes")
        self.assertIn("Kernel step skipped", self.out.getvalue())
        for exc in (KeyboardInterrupt, EOFError):
            p = self.printer()
            p._run = lambda *a, e=exc, **kw: (_ for _ in ()).throw(e())
            k.offer(p, "ask")
        self.assertIn("left out", self.out.getvalue())

    def test_printing_is_a_message_and_nothing_is_written(self):
        p = self.printer(state="printing")
        k.offer(p, "yes", image=self.image, read=lambda _q: "y", backup_dir=self.dir)
        self.assertIn("Kernel step skipped", self.out.getvalue())
        self.assertEqual(p.writes, [])

    def test_wrong_image_is_a_message_and_nothing_is_written(self):
        bad = self.dir / "bad.img"
        bad.write_bytes(b"x" * 10)
        p = self.printer()
        k.offer(p, "yes", image=bad, read=lambda _q: "y", backup_dir=self.dir)
        self.assertIn("not the known v6 image", self.out.getvalue())
        self.assertEqual(p.writes, [])

    def test_answering_no_leaves_the_printer_alone(self):
        p = self.printer()
        k.offer(p, "ask", image=self.image, read=lambda _q: "n", backup_dir=self.dir)
        self.assertEqual(p.writes, [])

    def test_full_run_flash_flag_restart(self):
        p = self.printer()
        now_t = [0.0]
        k.offer(p, "yes", image=self.image, read=lambda _q: "y", backup_dir=self.dir,
                connect=lambda: p.after_reboot(), sleep=lambda s: now_t.__setitem__(0, now_t[0] + s),
                clock=lambda: now_t[0])
        self.assertEqual(p.writes, ["recovery", "misc"])
        self.assertTrue(p.rebooted)
        self.assertIn("runs the v6 kernel", self.out.getvalue())

    def test_a_declined_final_question_writes_nothing(self):
        p = self.printer()
        answers = iter(["n"])
        k.offer(p, "yes", image=self.image, read=lambda _q: next(answers, "n"), backup_dir=self.dir)
        self.assertEqual(p.writes, [])

    def test_0304_without_the_phrase_writes_nothing(self):
        p = self.printer(firmware="01.01.03.04")
        k.offer(p, "yes", image=self.image, read=lambda _q: "y", backup_dir=self.dir)
        self.assertEqual(p.writes, [])
        self.assertIn("not confirmed", self.out.getvalue())

    def test_already_on_v6_is_left_alone(self):
        p = self.ready()
        k.set_flag(p, backup_dir=self.dir)
        p.uname = V6
        p.writes.clear()
        k.offer(p, "yes", image=self.image, read=lambda _q: "y", backup_dir=self.dir)
        self.assertEqual(p.writes, [])
        self.assertIn("already runs", self.out.getvalue())


class RestoreRecoveryTests(Base):
    STAMP = "20260101-000000"

    def made_backup(self, p, stamp=None):
        """A backup made earlier by backup(): returns the recovery-backup file."""
        k.backup(p, self.dir, stamp=stamp or self.STAMP)
        return self.dir / ("recovery-backup-%s.img" % (stamp or self.STAMP))

    def test_restores_the_whole_partition_by_partlabel_and_reads_it_back(self):
        p = self.printer()
        old = bytes(p.parts["recovery"])
        path = self.made_backup(p)
        k.flash(p, TEST_IMAGE, backup_dir=self.dir)
        self.assertNotEqual(bytes(p.parts["recovery"]), old)
        p.writes.clear()
        p.commands.clear()
        k.restore_recovery(p, path, backup_dir=self.dir)
        self.assertEqual(bytes(p.parts["recovery"]), old)
        self.assertEqual(p.writes, ["recovery"])
        self.assertEqual(bytes(p.parts["misc"]), bytes(p.MISC_SIZE))       # the flag was not touched
        dd = [c for c in p.commands if " of=" in c]
        self.assertEqual(dd, ["dd of=/dev/disk/by-partlabel/recovery bs=1M iflag=fullblock conv=fsync status=none"])
        self.assertIn("whole partition compared", self.out.getvalue())
        self.assertTrue(all("mmcblk" not in c for c in p.commands))

    def test_default_is_the_latest_backup(self):
        p = self.printer()
        first = bytes(p.parts["recovery"])
        self.made_backup(p, "20260101-000000")
        p.parts["recovery"][:5] = b"NEWER"
        newer = bytes(p.parts["recovery"])
        self.made_backup(p, "20260102-000000")
        p.parts["recovery"][:5] = b"WRONG"
        k.restore_recovery(p, backup_dir=self.dir)
        self.assertEqual(bytes(p.parts["recovery"]), newer)
        self.assertNotEqual(newer, first)
        k.restore_recovery(p, self.dir / "recovery-backup-20260101-000000.img", backup_dir=self.dir)   # --from
        self.assertEqual(bytes(p.parts["recovery"]), first)

    def test_no_backup_at_all_is_refused(self):
        p = self.printer()
        with self.assertRaises(k.KernelError) as cm:
            k.restore_recovery(p, backup_dir=self.dir)
        self.assertIn("no recovery-backup", str(cm.exception))
        self.assertEqual(p.writes, [])

    def test_a_changed_or_unlisted_backup_is_refused_before_the_printer_is_touched(self):
        p = self.printer()
        path = self.made_backup(p)
        p.commands.clear()
        path.write_bytes(path.read_bytes()[:-1] + b"\x01")
        with self.assertRaises(k.KernelError) as cm:
            k.restore_recovery(p, path, backup_dir=self.dir)
        self.assertIn("does not match", str(cm.exception))
        (self.dir / ("SHA256SUMS-%s.txt" % self.STAMP)).unlink()
        with self.assertRaises(k.KernelError) as cm:
            k.restore_recovery(p, path, backup_dir=self.dir)
        self.assertIn("cannot be verified", str(cm.exception))
        other = self.dir / "something.img"
        other.write_bytes(b"x")
        with self.assertRaises(k.KernelError):
            k.restore_recovery(p, other, backup_dir=self.dir)
        self.assertEqual(p.writes, [])
        self.assertEqual(p.commands, [])

    def test_refused_while_the_flag_is_set(self):
        p = self.ready()
        path = self.made_backup(p)
        k.set_flag(p, backup_dir=self.dir)
        p.writes.clear()
        with self.assertRaises(k.KernelError) as cm:
            k.restore_recovery(p, path, backup_dir=self.dir)
        self.assertIn("clear-flag", str(cm.exception))
        self.assertEqual(p.writes, [])
        k.clear_flag(p, backup_dir=self.dir)
        k.restore_recovery(p, path, backup_dir=self.dir)         # flag removed: now it works
        self.assertEqual(p.writes[-1], "recovery")

    def test_refused_while_busy(self):
        for kw in ({"state": "printing"}, {"state": "paused"}, {"heater": 60}):
            with self.subTest(kw=kw):
                p = self.printer(**kw)
                path = self.made_backup(self.printer())
                with self.assertRaises(install.PrinterBusy):
                    k.restore_recovery(p, path, backup_dir=self.dir)
                self.assertEqual(p.writes, [])

    def test_partition_size_must_match_the_backup(self):
        path = self.made_backup(self.printer())
        for size in (2 * 1048576, 8 * 1048576):
            p = self.printer(recovery_size=size)
            with self.assertRaises(k.KernelError) as cm:
                k.restore_recovery(p, path, backup_dir=self.dir)
            self.assertIn("partition is %d" % size, str(cm.exception))
            self.assertEqual(p.writes, [])

    def test_without_yes_nothing_is_written(self):
        p = self.printer()
        path = self.made_backup(p)
        p.parts["recovery"][:3] = b"abc"
        k.restore_recovery(p, path, backup_dir=self.dir, yes=False)
        self.assertEqual(p.writes, [])
        self.assertIn("Nothing written", self.out.getvalue())
        self.assertEqual(bytes(p.parts["recovery"][:3]), b"abc")

    def test_read_back_mismatch_is_reported(self):
        p = self.printer()
        path = self.made_backup(p)
        p.parts["recovery"][:3] = b"abc"
        p.corrupt_write = True
        with self.assertRaises(k.KernelError) as cm:
            k.restore_recovery(p, path, backup_dir=self.dir)
        self.assertIn("READ BACK DOES NOT MATCH", str(cm.exception))

    def test_0304_needs_the_extra_confirmation(self):
        p = self.printer(firmware="01.01.03.04")
        path = self.made_backup(p)
        p.writes.clear()
        with self.assertRaises(k.KernelError):
            k.restore_recovery(p, path, read=lambda _q: "yes", backup_dir=self.dir)
        self.assertEqual(p.writes, [])
        k.restore_recovery(p, path, read=lambda _q: k.ACCEPT_PHRASE, backup_dir=self.dir)
        k.restore_recovery(p, path, acked_0304=True, backup_dir=self.dir)
        self.assertEqual(p.writes, ["recovery", "recovery"])

    def test_0204_asks_nothing_extra(self):
        p = self.printer()
        path = self.made_backup(p)
        k.restore_recovery(p, path, read=lambda _q: self.fail("asked"), backup_dir=self.dir)

    def test_command_line(self):
        p = self.printer()
        path = self.made_backup(p)
        p.parts["recovery"][:3] = b"abc"
        with mock.patch.object(install.SSHPrinter, "open", return_value=p):
            self.assertEqual(k.main(["restore-recovery", "--host", "x", "--from", str(path), "--backup-dir", str(self.dir)]), 0)
            self.assertEqual(p.writes, [])                                        # no --yes
            self.assertEqual(k.main(["restore-recovery", "--host", "x", "--from", str(path), "--yes"]), 0)
        self.assertEqual(p.writes, ["recovery"])
        self.assertEqual(bytes(p.parts["recovery"][:3]), b"OLD")

    def test_the_way_back_is_described_in_rescue_help_status_and_the_offer(self):
        self.assertIn("restore-recovery", k.rescue_text())
        self.assertIn("restore-recovery", k.INTRO)
        k.show(k.read_state(self.printer()))
        self.assertIn("restore-recovery", self.out.getvalue())
        p = self.ready()
        k.set_flag(p, backup_dir=self.dir)
        p.uname = V6
        self.out.truncate(0)
        self.out.seek(0)
        k.offer(p, "yes", backup_dir=self.dir)
        self.assertIn("restore-recovery", self.out.getvalue())


class Boot0304BaselineTests(Base):
    FW = "01.01.03.04"

    def sums(self):
        return "".join(f.read_text() for f in sorted(self.dir.glob("SHA256SUMS-*.txt")))

    def test_backup_includes_boot_on_0304_only_and_never_writes_it(self):
        p = self.printer(firmware=self.FW)
        found = k.backup(p, self.dir)
        self.assertEqual(set(found), {"recovery", "misc", "boot"})
        self.assertEqual(found["boot"][0].read_bytes(), bytes(p.parts["boot"]))
        self.assertIn(hashlib.sha256(bytes(p.parts["boot"])).hexdigest(), self.sums())
        self.assertEqual(p.writes, [])
        other = self.dir / "o"
        found = k.backup(self.printer(), other)
        self.assertEqual(set(found), {"recovery", "misc"})
        self.assertFalse(list(other.glob("boot-backup-*")))

    def test_flash_creates_the_baseline_when_there_is_none(self):
        p = self.printer(firmware=self.FW)
        self.assertIsNone(k.boot_baseline(self.dir))
        k.flash(p, TEST_IMAGE, acked_0304=True, backup_dir=self.dir)
        self.assertEqual(k.boot_baseline(self.dir)[0], hashlib.sha256(bytes(p.parts["boot"])).hexdigest())
        self.assertEqual(set(p.writes), {"recovery"})        # boot is only read
        self.assertIn("none yet", self.out.getvalue())

    def test_set_flag_goes_on_when_boot_is_the_baseline(self):
        p = self.printer(firmware=self.FW)
        k.flash(p, TEST_IMAGE, acked_0304=True, backup_dir=self.dir)
        k.set_flag(p, acked_0304=True, backup_dir=self.dir)
        self.assertEqual(p.writes, ["recovery", "misc"])
        self.assertIn("same as in", self.out.getvalue())

    def test_set_flag_refused_when_boot_changed_since_the_baseline(self):
        p = self.printer(firmware=self.FW)
        k.flash(p, TEST_IMAGE, acked_0304=True, backup_dir=self.dir)
        p.parts["boot"][:7] = b"CHANGED"
        with self.assertRaises(k.KernelError) as cm:
            k.set_flag(p, acked_0304=True, backup_dir=self.dir)
        self.assertIn("'boot' changed since the baseline", str(cm.exception))
        self.assertEqual(p.writes, ["recovery"])
        self.assertIn("CHANGED since", self.out.getvalue())

    def test_the_baseline_is_the_oldest_backup_not_the_newest(self):
        p = self.printer(firmware=self.FW)
        k.backup(p, self.dir, stamp="20260101-000000")
        first = hashlib.sha256(bytes(p.parts["boot"])).hexdigest()
        p.parts["boot"][:7] = b"CHANGED"
        k.backup(p, self.dir, stamp="20260102-000000")
        self.assertEqual(k.boot_baseline(self.dir)[0], first)

    def test_flash_then_set_flag_in_the_same_second_keeps_every_line_of_the_sums_file(self):
        p = self.printer(firmware=self.FW)
        with mock.patch.object(k.time, "strftime", return_value="20260101-000000"):
            k.flash(p, TEST_IMAGE, acked_0304=True, backup_dir=self.dir)
            k.set_flag(p, acked_0304=True, backup_dir=self.dir)
        text = self.sums()
        for name in ("recovery-backup-", "misc-backup-", "boot-backup-"):
            self.assertEqual(text.count(name), 1, text)

    def test_set_flag_without_a_baseline_records_one(self):
        p = self.ready(firmware=self.FW)
        k.set_flag(p, acked_0304=True, backup_dir=self.dir)
        self.assertIsNotNone(k.boot_baseline(self.dir))
        self.assertEqual(p.writes, ["misc"])

    def test_dry_run_writes_no_baseline(self):
        p = self.printer(firmware=self.FW)
        k.flash(p, TEST_IMAGE, acked_0304=True, backup_dir=self.dir, yes=False)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_0204_is_unchanged_boot_stock_decides(self):
        p = self.printer()
        k.flash(p, TEST_IMAGE, backup_dir=self.dir)
        self.assertFalse(list(self.dir.glob("boot-backup-*")))
        self.assertNotIn("baseline", self.out.getvalue())
        p.parts["boot"][:7] = b"CHANGED"
        with self.assertRaises(k.KernelError) as cm:
            k.set_flag(p, backup_dir=self.dir)
        self.assertIn("'boot' is not the factory", str(cm.exception))
        self.assertNotIn("baseline", str(cm.exception))


class RestartTimeoutTests(Base):
    def test_default_timeout_is_180_and_still_a_parameter(self):
        self.assertEqual(inspect.signature(k.reboot_and_check).parameters["timeout"].default, 180)

    def test_default_gives_up_after_180_seconds_with_the_maskrom_text(self):
        p = self.ready()
        t = [0.0]

        def never():
            raise OSError("no route")
        q = k.reboot_and_check(p, True, connect=never, sleep=lambda s: t.__setitem__(0, t[0] + s), clock=lambda: t[0])
        self.assertIsNone(q)
        self.assertGreaterEqual(t[0], 180)
        self.assertLess(t[0], 200)
        text = self.out.getvalue()
        self.assertIn("DID NOT COME BACK within 180 s", text)
        self.assertIn("0x00004000", text)

    def test_a_printer_that_is_up_after_70_seconds_is_found(self):
        p = self.ready()
        t = [0.0]
        calls = []

        def connect():
            calls.append(t[0])
            if t[0] < 70:
                raise OSError("not yet")
            return p.after_reboot()
        q = k.reboot_and_check(p, False, connect=connect, sleep=lambda s: t.__setitem__(0, t[0] + s), clock=lambda: t[0])
        self.assertIsNotNone(q)

    def test_the_timeout_can_be_given(self):
        p = self.ready()
        t = [0.0]

        def never():
            raise OSError("no route")
        k.reboot_and_check(p, True, connect=never, timeout=60, sleep=lambda s: t.__setitem__(0, t[0] + s), clock=lambda: t[0])
        self.assertLess(t[0], 80)
        self.assertIn("within 60 s", self.out.getvalue())


class ModuleEntryTest(unittest.TestCase):
    def test_module_json_is_a_files_less_optional_entry_with_the_gpl_sources(self):
        import build
        mod = next(m for m in build.load_modules() if m["id"] == "kernel-v6")
        self.assertIs(mod["default"], False)
        self.assertEqual(mod["files"], {})
        self.assertTrue(mod["question"])
        for needle in ("709c51c64e1652d4f8c87b1815db86f56d188268", "5.10.160", "q2_kernel.fragment", "swap.fragment",
                       "memcg.fragment", "lcd_vk2c21", REAL_SHA, "7434240"):
            self.assertIn(needle, mod["note"])


if __name__ == "__main__":
    unittest.main()
