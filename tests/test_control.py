"""Planning, sending and reading back EC writes against the fake EC."""

import itertools
import unittest
from dataclasses import replace

from fake_ec import CUSTOM, WRITES, FakeEC

from bladectl import control, models
from bladectl.control import Refused, Settings, WriteFailed
from bladectl.ec import CpuLevel, FanMode, GpuLevel, PerfMode
from bladectl.packet import ReplyError

PROFILE = models.find(0x1532, 0x029F)
SILENT, BALANCED = 5, 0
LEVELS = {
    "cpu": [m.name.lower() for m in CpuLevel],
    "gpu": [m.name.lower() for m in GpuLevel],
}
# Allows every CPU level, so the forbidden check itself is what stops a plan.
PERMISSIVE = replace(
    PROFILE, allowed={**PROFILE.allowed, "cpu_level": frozenset(LEVELS["cpu"])}
)
NIGHT = Settings("custom", cpu_level="medium", gpu_level="high", max_fan=True)


def no_sleep(_seconds):
    pass


def fake(perf=SILENT, fan=0, cpu=1, gpu=0, pmc=0x00, actual=2000):
    return FakeEC(
        perf=[(perf, fan), (perf, fan)],
        levels={1: cpu, 2: gpu},
        pmc=pmc,
        actual={1: actual, 2: actual},
    )


def named(snapshot):
    """A fake EC snapshot as settings; Custom if either zone is in it."""
    modes = [p for p, _ in snapshot["perf"]]
    perf = CUSTOM if CUSTOM in modes else modes[0]
    return {
        "perf_mode": PerfMode(perf).name.lower(),
        "fan_mode": FanMode(snapshot["perf"][0][1]).name.lower(),
        "cpu_level": CpuLevel(snapshot["levels"][1]).name.lower(),
        "gpu_level": GpuLevel(snapshot["levels"][2]).name.lower(),
        "max_fan": bool(snapshot["pmc"] & 0x02),
    }


def writes(ec):
    return [command for command, _ in ec.sent if command in WRITES]


def kinds(steps):
    return [s.describe() for s in steps]


class PlanTest(unittest.TestCase):
    def test_night_boost_from_custom_raises_the_gpu_then_max_fan(self):
        current = Settings("custom", cpu_level="medium", gpu_level="low")
        steps = control.plan(current, NIGHT, PROFILE)
        self.assertEqual(kinds(steps), ["gpu level high", "max fan on"])
        self.assertEqual(steps[-1].after, NIGHT)

    def test_entering_custom_sends_levels_the_ec_already_stores(self):
        stored = Settings("silent", cpu_level="low", gpu_level="high")
        target = replace(stored, perf_mode="custom")
        levels = ["cpu level low", "gpu level high"]
        self.assertEqual(
            kinds(control.plan(stored, target, PROFILE)),
            ["mode custom, fan auto", *levels],
        )
        manual = replace(target, fan_mode="manual", fan_rpm=4500)
        self.assertEqual(
            kinds(control.plan(target, manual, PROFILE)),
            ["mode custom, fan manual", *levels, "fan set point 4500 RPM"],
        )
        self.assertEqual(control.plan(target, target, PROFILE), [])

    def test_levels_are_ordered_around_the_forbidden_pair(self):
        boost_low = Settings("custom", cpu_level="boost", gpu_level="low")
        medium_high = Settings("custom", cpu_level="medium", gpu_level="high")
        up = control.plan(boost_low, medium_high, PERMISSIVE)
        self.assertEqual(kinds(up), ["cpu level medium", "gpu level high"])
        down = control.plan(medium_high, boost_low, PERMISSIVE)
        self.assertEqual(kinds(down), ["gpu level low", "cpu level boost"])

    def test_entering_custom_onto_stored_forbidden_levels_is_refused(self):
        stored = Settings("silent", cpu_level="boost", gpu_level="high")
        target = Settings("custom", cpu_level="medium", gpu_level="high")
        with self.assertRaises(Refused):
            control.plan(stored, target, PERMISSIVE)

    def test_a_forbidden_target_is_refused_even_if_its_values_are_allowed(self):
        current = Settings("custom", cpu_level="medium", gpu_level="low")
        for cpu in ("boost", "overclock"):
            target = Settings("custom", cpu_level=cpu, gpu_level="high")
            with self.subTest(cpu), self.assertRaises(Refused) as raised:
                control.plan(current, target, PERMISSIVE)
            self.assertIn("forbidden", str(raised.exception))

    def test_values_outside_the_profile_are_refused(self):
        current = Settings("silent", cpu_level="medium", gpu_level="low")
        manual = Settings("balanced", fan_mode="manual")
        for target in (
            Settings("hyperboost"),
            Settings("performance"),
            Settings("custom", cpu_level="boost", gpu_level="low"),
            Settings("custom", cpu_level="overclock", gpu_level="low"),
            Settings("silent", max_fan=True),
            Settings("balanced", max_fan=True),
            Settings("silent", fan_mode="manual", fan_rpm=3000),
            replace(manual, fan_rpm=2050),
            replace(manual, fan_rpm=1900),
            replace(manual, fan_rpm=5100),
            replace(manual, fan_rpm=None),
            Settings("silent", fan_rpm=3000),
        ):
            with self.subTest(target), self.assertRaises(Refused):
                control.plan(current, target, PROFILE)

    def test_a_manual_set_point_may_only_raise_the_fans(self):
        current = Settings("balanced", cpu_level="medium", gpu_level="low")
        target = replace(current, fan_mode="manual", fan_rpm=3000)
        with self.assertRaises(Refused):
            control.plan(current, target, PROFILE, fan_now=3400)
        steps = control.plan(current, replace(target, fan_rpm=3500), PROFILE, 3400)
        self.assertEqual(
            kinds(steps), ["mode balanced, fan manual", "fan set point 3500 RPM"]
        )

    def test_below_auto_allows_a_lower_set_point_and_nothing_else(self):
        current = Settings("balanced", cpu_level="medium", gpu_level="low")
        low = replace(current, fan_mode="manual", fan_rpm=2000)
        steps = control.plan(current, low, PROFILE, 3400, below_auto=True)
        self.assertEqual(
            kinds(steps), ["mode balanced, fan manual", "fan set point 2000 RPM"]
        )
        for target in (
            replace(low, fan_rpm=1900),  # under the profile's floor
            replace(low, perf_mode="silent"),  # Silent takes no manual fan
        ):
            with self.subTest(target), self.assertRaises(Refused):
                control.plan(current, target, PROFILE, 3400, below_auto=True)

    def test_max_fan_goes_off_before_leaving_custom(self):
        current = Settings("custom", cpu_level="medium", gpu_level="high", max_fan=True)
        target = Settings("silent", cpu_level="medium", gpu_level="high")
        steps = control.plan(current, target, PROFILE)
        self.assertEqual(kinds(steps), ["max fan off", "mode silent, fan auto"])

    def test_a_forbidden_state_is_left_with_the_first_write(self):
        current = Settings("custom", cpu_level="boost", gpu_level="high", max_fan=True)
        target = Settings("silent", cpu_level="boost", gpu_level="high")
        self.assertEqual(
            kinds(control.plan(current, target, PERMISSIVE)), ["mode silent, fan auto"]
        )

    def test_no_change_is_an_empty_plan(self):
        current = Settings("silent", cpu_level="medium", gpu_level="low")
        self.assertEqual(control.plan(current, current, PROFILE), [])

    def test_a_profile_without_writes_refuses(self):
        read_only = replace(PROFILE, writes=frozenset())
        with self.assertRaises(Refused):
            control.plan(Settings("silent"), NIGHT, read_only)


class ApplyTest(unittest.TestCase):
    def test_night_boost_from_silent_is_sent_in_order_and_reads_back(self):
        ec = fake(SILENT, cpu=1, gpu=0)
        steps, final = control.apply(ec, NIGHT, PROFILE, sleep=no_sleep)
        self.assertEqual(final, NIGHT)
        self.assertEqual(writes(ec), [0x0D02, 0x0D02, 0x0D07, 0x0D07, 0x070F])
        self.assertEqual(ec.sent[0][0], 0x0D82)  # starts with a read
        self.assertEqual(
            [args for command, args in ec.sent if command in WRITES],
            [
                b"\x01\x01\x04\x00",
                b"\x01\x02\x04\x00",
                b"\x01\x01\x01",
                b"\x01\x02\x02",
                b"\x02",
            ],
        )

    def test_an_ignored_write_is_sent_again(self):
        ec = fake(CUSTOM)
        ec.ignore[0x0D07] = 1
        slept = []
        control.apply(ec, replace(NIGHT, max_fan=False), PROFILE, sleep=slept.append)
        self.assertEqual(writes(ec).count(0x0D07), 2)
        self.assertEqual(slept, [control.REREAD_DELAY, control.RESEND_DELAY])

    def test_a_write_that_never_shows_restores_silent(self):
        ec = fake(CUSTOM)
        ec.ignore[0x0D07] = 99
        with self.assertRaises(WriteFailed) as raised:
            control.apply(ec, NIGHT, PROFILE, sleep=no_sleep)
        self.assertTrue(raised.exception.restored)
        self.assertEqual(writes(ec).count(0x0D07), control.WRITE_ATTEMPTS)
        self.assertEqual(ec.state["perf"], [(SILENT, 0), (SILENT, 0)])
        self.assertNotIn(0x070F, writes(ec))  # Max Fan never went on

    def test_a_failed_restore_is_reported(self):
        ec = fake(CUSTOM)
        ec.ignore.update({0x0D07: 99, 0x0D02: 99})
        with self.assertRaises(WriteFailed) as raised:
            control.apply(ec, NIGHT, PROFILE, sleep=no_sleep)
        self.assertFalse(raised.exception.restored)
        self.assertIn("restoring", str(raised.exception))

    def test_an_unechoed_write_fails_and_restores(self):
        ec = fake(CUSTOM)
        original = ec.exchange

        def garble(request):
            reply = original(request)
            if request.command == 0x0D07:
                return replace(reply, args=bytes(80))
            return reply

        ec.exchange = garble
        with self.assertRaises(WriteFailed) as raised:
            control.apply(ec, NIGHT, PROFILE, sleep=no_sleep)
        self.assertTrue(raised.exception.restored)

    def test_max_fan_keeps_the_other_control_bits(self):
        ec = fake(CUSTOM, pmc=0x05)
        on = Settings("custom", cpu_level="medium", gpu_level="low", max_fan=True)
        control.apply(ec, on, PROFILE, sleep=no_sleep)
        self.assertEqual(ec.state["pmc"], 0x07)
        control.apply(ec, replace(on, max_fan=False), PROFILE, sleep=no_sleep)
        self.assertEqual(ec.state["pmc"], 0x05)

    def test_dry_run_sends_only_reads(self):
        ec = fake(SILENT)
        steps, settings = control.apply(ec, NIGHT, PROFILE, dry_run=True)
        self.assertEqual(len(steps), 4)  # mode, both levels, max fan
        self.assertEqual(settings.perf_mode, "silent")
        self.assertEqual(writes(ec), [])

    def test_restore_turns_max_fan_off_in_custom_then_goes_silent(self):
        ec = fake(CUSTOM, cpu=1, gpu=2, pmc=0x02)
        _, final = control.restore(ec, PROFILE, sleep=no_sleep)
        self.assertEqual(
            (final.perf_mode, final.fan_mode, final.max_fan), ("silent", "auto", False)
        )
        self.assertEqual(writes(ec), [0x070F, 0x0D02, 0x0D02])

    def test_restore_from_manual_fan_returns_to_auto(self):
        ec = fake(BALANCED, fan=1)
        ec.state["setpoint"] = {1: 3500, 2: 3500}
        _, final = control.restore(ec, PROFILE, sleep=no_sleep)
        self.assertEqual(
            (final.perf_mode, final.fan_mode, final.fan_rpm), ("silent", "auto", None)
        )

    def test_restore_writes_silent_when_the_settings_do_not_read(self):
        diverged = fake(CUSTOM, cpu=1, gpu=2, pmc=0x02)
        diverged.state["perf"] = [(CUSTOM, 0), (SILENT, 0)]
        for name, ec in (("zones", diverged), ("level", fake(CUSTOM, cpu=9))):
            with self.subTest(name):
                with self.assertRaises((ReplyError, ValueError)):
                    control.restore(ec, PROFILE, dry_run=True, sleep=no_sleep)
                self.assertEqual(writes(ec), [])
                _, final = control.restore(ec, PROFILE, sleep=no_sleep)
                self.assertEqual(final, Settings("silent"))
                self.assertEqual(ec.state["perf"], [(SILENT, 0), (SILENT, 0)])
                self.assertFalse(ec.state["pmc"] & 0x02)

    def test_an_experimental_profile_needs_the_flag(self):
        experimental = replace(PROFILE, tier="experimental")
        ec = fake(SILENT)
        with self.assertRaises(Refused):
            control.apply(ec, NIGHT, experimental, sleep=no_sleep)
        with self.assertRaises(Refused):
            control.restore(ec, experimental, sleep=no_sleep)
        self.assertEqual(ec.sent, [])
        control.apply(ec, NIGHT, experimental, experimental=True, sleep=no_sleep)

    def test_an_unknown_level_byte_is_refused_before_any_write(self):
        ec = fake(CUSTOM, cpu=9)
        with self.assertRaises(Refused):
            control.apply(ec, NIGHT, PROFILE, sleep=no_sleep)
        self.assertEqual(writes(ec), [])

    def test_no_state_on_the_way_is_ever_forbidden(self):
        # Every allowed start and target, with boost and overclock allowed so
        # that the planner, not the allowlist, keeps the EC out of the pair.
        def states():
            for perf, cpu, gpu in itertools.product(
                ("silent", "balanced", "custom"), LEVELS["cpu"], LEVELS["gpu"]
            ):
                for max_fan in (False, True) if perf == "custom" else (False,):
                    yield Settings(perf, cpu_level=cpu, gpu_level=gpu, max_fan=max_fan)

        allowed = [s for s in states() if not PROFILE.is_forbidden(s.as_dict())]
        refused = sent = 0
        for start, target in itertools.product(allowed, allowed):
            ec = fake(
                PerfMode[start.perf_mode.upper()],
                cpu=CpuLevel[start.cpu_level.upper()],
                gpu=GpuLevel[start.gpu_level.upper()],
                pmc=0x02 if start.max_fan else 0,
            )
            try:
                control.apply(ec, target, PERMISSIVE, sleep=no_sleep)
                sent += 1
            except Refused:
                refused += 1
                self.assertEqual(writes(ec), [], (start, target))
                # only a stored forbidden pair blocks entering Custom
                self.assertNotEqual(start.perf_mode, "custom")
                self.assertTrue(
                    PROFILE.is_forbidden({**start.as_dict(), "perf_mode": "custom"})
                )
            for snapshot in ec.history:
                self.assertFalse(PROFILE.is_forbidden(named(snapshot)), (start, target))
        self.assertGreater(sent, 2500)
        self.assertGreater(refused, 0)


class ProfileTest(unittest.TestCase):
    def test_the_supported_profile_allows_writes_without_the_forbidden_cpu(self):
        self.assertEqual(PROFILE.writes, frozenset(WRITES))
        self.assertFalse({"boost", "overclock"} & PROFILE.allowed["cpu_level"])
        self.assertEqual(
            PROFILE.restore,
            {"perf_mode": "silent", "fan_mode": "auto", "max_fan": False},
        )
        self.assertEqual(PROFILE.fan_rpm, (2000, 5000))
        self.assertTrue(
            PROFILE.is_forbidden(
                {"perf_mode": "custom", "cpu_level": "boost", "gpu_level": "high"}
            )
        )
        # the levels act only in Custom
        self.assertFalse(
            PROFILE.is_forbidden(
                {"perf_mode": "silent", "cpu_level": "boost", "gpu_level": "high"}
            )
        )

    def test_a_profile_naming_an_unknown_setting_is_refused(self):
        def profile(rule):
            return (
                '{"format": "bladectl-profile/1", "name": "x", "model": "x", '
                '"vid": "0x1532", "pid": "0x0001", "tier": "community", '
                '"reads": [], "writes": [], "forbidden": [' + rule + "]}"
            )

        models.load(profile('{"gpu_level": ["high"]}'))
        for rule in ('{"fan_speed": [1]}', '{"gpu_level": ["ultra"]}', '{"x": 1}'):
            with self.subTest(rule), self.assertRaises(ValueError):
                models.load(profile(rule))
        with self.assertRaises(ValueError):
            models.load(profile('{"evidence": "names no setting"}'))


if __name__ == "__main__":
    unittest.main()
