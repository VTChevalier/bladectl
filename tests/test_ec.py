"""Decoding of the read queries against recorded 0x029F answers."""

import unittest

from fake_ec import FakeEC

from bladectl import ec, models
from bladectl.packet import Status


class StateTest(unittest.TestCase):
    def test_recorded_state_decodes(self):
        state, errors = ec.read_state(FakeEC())
        self.assertEqual(errors, {})
        self.assertEqual(
            state.as_dict(),
            {
                "perf_mode": "balanced",
                "fan_mode": "auto",
                "cpu_level": "medium",
                "gpu_level": "high",
                "max_fan": False,
                "fan_setpoint_rpm": [0, 0],
                "fan_rpm": [2000, 1800],
                "ec_cpu_c": 62,
                "ec_gpu_c": 48,
                "power_source": 0x12,
            },
        )

    def test_max_fan_is_only_bit_two(self):
        self.assertTrue(ec.max_fan(FakeEC(pmc=0x02 | 0x01 | 0x08)))
        self.assertFalse(ec.max_fan(FakeEC(pmc=0x01 | 0x04 | 0x08)))

    def test_missing_sensor_reads_none(self):
        self.assertEqual(ec.ec_temperatures(FakeEC(temps=[2, 0, 255])), (None, None))

    def test_diverged_zones_are_an_error_not_a_guess(self):
        state, errors = ec.read_state(FakeEC(perf=[(5, 0), (0, 0)]))
        self.assertIn("mode", errors)
        self.assertIsNone(state.perf_mode)
        self.assertEqual(state.fan_rpm, [2000, 1800])  # other reads still run

    def test_a_refused_read_is_reported(self):
        fake = FakeEC()
        fake.statuses[0x0D85] = [Status.NOT_SUPPORTED]
        state, errors = ec.read_state(fake)
        self.assertEqual(errors, {"temperatures": "not_supported"})
        self.assertIsNone(state.ec_cpu_c)

    def test_state_sends_only_read_commands(self):
        fake = FakeEC()
        ec.read_state(fake)
        writes = {0x0D02, 0x0D07, 0x0D01, 0x070F}
        self.assertFalse({command for command, _ in fake.sent} & writes)


class ProfileTest(unittest.TestCase):
    def test_blade_16_2023_is_the_supported_model(self):
        profile = models.find(0x1532, 0x029F)
        self.assertEqual((profile.tier, profile.model), ("supported", "RZ09-0483"))
        self.assertEqual(profile.writes, frozenset())
        self.assertIsNone(models.find(0x1532, 0x0001))

    def test_unknown_format_or_tier_is_refused(self):
        with self.assertRaises(ValueError):
            models.load('{"format": "other/1"}')
        with self.assertRaises(ValueError):
            models.load('{"format": "bladectl-profile/1", "tier": "trusted"}')


if __name__ == "__main__":
    unittest.main()
