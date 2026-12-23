"""Device discovery, ioctl numbers and the retry policy."""

import tempfile
import unittest
from pathlib import Path

from fake_ec import FakeEC

from bladectl import hidraw
from bladectl.packet import Packet, ReplyError, Status


def node(root: Path, name: str, hid_id: str, interface: str | None) -> None:
    usb = root / "devices" / name
    hid = usb / "hid"
    hid.mkdir(parents=True)
    (hid / "uevent").write_text(f"DRIVER=hid-generic\nHID_ID={hid_id}\n")
    if interface is not None:
        (usb / "bInterfaceNumber").write_text(interface + "\n")
    (root / "class").mkdir(exist_ok=True)
    (root / "class" / name).mkdir()
    (root / "class" / name / "device").symlink_to(hid)


class DiscoveryTest(unittest.TestCase):
    def test_razer_usb_nodes_interface_zero_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            node(root, "hidraw0", "0018:000004F3:00003297", None)  # touchpad, I2C
            node(root, "hidraw3", "0003:00001532:0000029F", "02")
            node(root, "hidraw1", "0003:00001532:0000029F", "00")
            found = hidraw.candidates(root / "class")
        self.assertEqual(
            [(c.node, c.interface) for c in found],
            [("/dev/hidraw1", 0), ("/dev/hidraw3", 2)],
        )
        self.assertEqual(found[0].pid, 0x029F)

    def test_hid_id_needs_usb_bus(self):
        self.assertEqual(
            hidraw.parse_hid_id("HID_ID=0003:00001532:0000029F"), (0x1532, 0x29F)
        )
        self.assertIsNone(hidraw.parse_hid_id("HID_ID=0018:000004F3:00003297"))

    def test_ioctl_numbers_match_linux_hidraw_h(self):
        # HIDIOCSFEATURE(91) / HIDIOCGFEATURE(91)
        self.assertEqual(hidraw.HIDIOCSFEATURE, 0xC05B4806)
        self.assertEqual(hidraw.HIDIOCGFEATURE, 0xC05B4807)


class RetryTest(unittest.TestCase):
    def setUp(self):
        self.ec = FakeEC()
        self.slept: list[float] = []

    def send(self, command=0x078F, args=b"\0"):
        return hidraw.send(self.ec, Packet(command, args), self.slept.append)

    def test_busy_is_retried_quickly(self):
        self.ec.statuses[0x078F] = [Status.BUSY, Status.BUSY]
        self.send()
        self.assertEqual(self.slept, [hidraw.BUSY_BACKOFF] * 2)

    def test_failure_backs_off_then_gives_up(self):
        self.ec.statuses[0x078F] = [Status.FAILURE] * hidraw.MAX_ATTEMPTS
        with self.assertRaises(ReplyError):
            self.send()
        self.assertEqual(self.slept, [hidraw.RETRY_BACKOFF] * (hidraw.MAX_ATTEMPTS - 1))
        self.assertEqual(len(self.ec.sent), hidraw.MAX_ATTEMPTS)

    def test_not_supported_is_final(self):
        with self.assertRaises(ReplyError) as raised:
            self.send(0x0086, bytes([0, 0]))
        self.assertEqual(raised.exception.reason, "not_supported")
        self.assertEqual((len(self.ec.sent), self.slept), (1, []))


if __name__ == "__main__":
    unittest.main()
