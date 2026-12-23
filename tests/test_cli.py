"""CLI contract: usage, exit codes, set and restore."""

import contextlib
import io
import unittest
from unittest import mock

from fake_ec import WRITES, FakeEC

from bladectl import cli, control, hidraw
from bladectl.control import Settings

SILENT, CUSTOM = 5, 4


def run(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(args))
    return code, out.getvalue(), err.getvalue()


class Device(FakeEC):
    """A fake EC that the CLI can open and close."""

    def close(self):
        self.closed = True


def device(perf=SILENT, cpu=1, gpu=0):
    ec = Device(perf=[(perf, 0), (perf, 0)], levels={1: cpu, 2: gpu})
    node = hidraw.Candidate("/dev/hidraw9", 0x1532, 0x029F, 0)
    return ec, mock.patch.object(cli, "_open", return_value=(ec, node))


def writes(ec):
    return [command for command, _ in ec.sent if command in WRITES]


class CliTest(unittest.TestCase):
    def test_bare_command_prints_usage_and_exits_zero(self):
        code, out, _ = run()
        self.assertEqual(code, 0)
        self.assertIn("usage: bladectl", out)

    def test_unknown_command_exits_one_naming_help(self):
        code, out, err = run("fan", "5000")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("--help", err)

    def test_probe_sends_only_reads(self):
        self.assertFalse(set(cli.PROBES) & WRITES)


class WriteCliTest(unittest.TestCase):
    def setUp(self):
        for name in ("REREAD_DELAY", "RESEND_DELAY"):
            patcher = mock.patch.object(control, name, 0)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_dry_run_lists_the_writes_and_sends_none(self):
        ec, opened = device(SILENT)
        with opened:
            code, out, _ = run(
                "set", "mode=custom", "gpu=high", "max-fan=on", "--dry-run"
            )
        self.assertEqual(code, 0)
        self.assertIn("would send:", out)
        self.assertIn("max fan on", out)
        self.assertEqual(writes(ec), [])
        self.assertTrue(ec.closed)

    def test_set_reads_back_and_reports_json(self):
        ec, opened = device(CUSTOM)
        with opened:
            code, out, _ = run("set", "gpu=high", "--json")
        self.assertEqual(code, 0)
        self.assertIn('"gpu_level": "high"', out)
        self.assertEqual(writes(ec), [0x0D07])

    def test_unset_keys_keep_mode_and_levels_and_the_fan_returns_to_auto(self):
        current = Settings(
            "custom",
            fan_mode="manual",
            cpu_level="medium",
            gpu_level="low",
            max_fan=True,
            fan_rpm=4000,
        )
        self.assertEqual(
            cli.target_from(current, {"gpu": "high"}),
            Settings("custom", cpu_level="medium", gpu_level="high", max_fan=True),
        )
        silent = cli.target_from(current, {"mode": "silent"})
        self.assertEqual((silent.max_fan, silent.fan_mode), (False, "auto"))
        self.assertEqual(cli.target_from(current, {"fan": "4500"}).fan_rpm, 4500)

    def test_bad_settings_exit_one_without_writing(self):
        ec, opened = device(SILENT)
        for args in (
            ["set"],
            ["set", "speed=9"],
            ["set", "fan=fast"],
            ["set", "mode=custom", "mode=silent"],
            ["set", "mode=silent", "cpu=low"],
            ["set", "max-fan=maybe"],
            ["restore", "mode=silent"],
            ["set", "mode=silent", "--force"],
        ):
            with self.subTest(args), opened:
                code, _, err = run(*args)
            self.assertEqual(code, 1)
            self.assertIn("--help", err)
        self.assertEqual(writes(ec), [])

    def test_a_refused_change_exits_one(self):
        ec, opened = device(CUSTOM)
        with opened:
            code, _, err = run("set", "cpu=boost", "gpu=high")
        self.assertEqual(code, 1)
        self.assertIn("refused", err)
        self.assertEqual(writes(ec), [])

    def test_a_failed_write_exits_three_after_restoring(self):
        ec, opened = device(CUSTOM)
        ec.ignore[0x0D07] = 99
        with opened:
            code, _, err = run("set", "gpu=high")
        self.assertEqual(code, 3)
        self.assertIn("restored", err)
        self.assertEqual(ec.state["perf"], [(SILENT, 0), (SILENT, 0)])

    def test_restore_puts_silent_back(self):
        ec, opened = device(CUSTOM, gpu=2)
        with opened:
            code, out, _ = run("restore")
        self.assertEqual(code, 0)
        self.assertIn("silent", out)
        self.assertEqual(ec.state["perf"], [(SILENT, 0), (SILENT, 0)])

    def test_a_failed_restore_exits_four(self):
        ec, opened = device(CUSTOM)
        ec.ignore[0x0D02] = 99
        with opened:
            code, _, _ = run("restore")
        self.assertEqual(code, 4)


if __name__ == "__main__":
    unittest.main()
