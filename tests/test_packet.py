"""Wire layout, checksum and reply checks of the EC report."""

import unittest

from bladectl.packet import WIRE_SIZE, Packet, ReplyError, Status, checksum


class PacketTest(unittest.TestCase):
    def test_encode_places_every_field(self):
        wire = Packet(0x0D82, bytes([0, 1, 0, 0])).encode()
        self.assertEqual(len(wire), WIRE_SIZE)
        self.assertEqual(wire[:8], bytes([0x00, 0x1F, 0, 0, 0, 4, 0x0D, 0x82]))
        self.assertEqual(wire[8:12], bytes([0, 1, 0, 0]))
        # XOR from byte 2: the transaction id is not covered
        self.assertEqual(wire[88], 4 ^ 0x0D ^ 0x82 ^ 1)
        self.assertEqual(wire[89], 0)

    def test_checksum_skips_status_and_transaction_id(self):
        body = bytearray(WIRE_SIZE)
        body[0], body[1] = 0xFF, 0xFF
        self.assertEqual(checksum(body), 0)

    def test_decode_inverts_encode(self):
        sent = Packet(0x0D85, bytes([2, 62, 48]), status=Status.OK, remaining=3)
        back = Packet.decode(sent.encode())
        self.assertEqual(
            (back.command, back.status, back.remaining, back.data_size),
            (0x0D85, Status.OK, 3, 3),
        )
        self.assertEqual(back.args[:3], bytes([2, 62, 48]))
        with self.assertRaises(ValueError):
            Packet.decode(bytes(89))

    def test_too_many_args_are_refused(self):
        Packet(0x0D82, bytes(80))
        with self.assertRaises(ValueError):
            Packet(0x0D82, bytes(81))

    def test_reply_checks(self):
        request = Packet(0x0D82, bytes([0, 1, 0, 0]))
        request.check_reply(Packet(0x0D82, status=Status.OK))
        cases = {
            "busy": Packet(0x0D82, status=Status.BUSY),
            "not_supported": Packet(0x0D82, status=Status.NOT_SUPPORTED),
            "mismatch": Packet(0x0D87, status=Status.OK),
        }
        for reason, reply in cases.items():
            with self.subTest(reason), self.assertRaises(ReplyError) as raised:
                request.check_reply(reply)
            self.assertEqual(raised.exception.reason, reason)
        with self.assertRaises(ReplyError):
            request.check_reply(Packet(0x0D82, status=0x09))
        with self.assertRaises(ReplyError):
            request.check_reply(Packet(0x0D82, status=Status.OK, transaction_id=0xFF))

    def test_remaining_may_differ_only_for_known_commands(self):
        Packet(0x0D85).check_reply(Packet(0x0D85, status=Status.OK, remaining=3))
        with self.assertRaises(ReplyError):
            Packet(0x0D82).check_reply(Packet(0x0D82, status=Status.OK, remaining=3))


if __name__ == "__main__":
    unittest.main()
