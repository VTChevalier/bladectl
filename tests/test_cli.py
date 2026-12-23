"""CLI contract: usage, exit codes."""

import contextlib
import io
import unittest

from bladectl import cli


def run(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(args))
    return code, out.getvalue(), err.getvalue()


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
        self.assertFalse(set(cli.PROBES) & {0x0D02, 0x0D07, 0x0D01, 0x070F})


if __name__ == "__main__":
    unittest.main()
