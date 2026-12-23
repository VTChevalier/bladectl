"""The 90-byte EC report: encoding, checksum and reply classification.

Layout and status codes follow razer-ctl v0.9.8 `librazer/src/packet.rs`.
"""

from dataclasses import dataclass, field
from enum import IntEnum

WIRE_SIZE = 90
MAX_ARGS = 80
TRANSACTION_ID = 0x1F
CRC_OFFSET = 88
# Commands whose replies legitimately change remaining_packets (packet.rs).
REMAINING_MAY_DIFFER = frozenset({0x0792, 0x078F, 0x0D85, 0x078C})


class Status(IntEnum):
    """Status byte of a report."""

    NEW = 0x00
    BUSY = 0x01
    OK = 0x02
    FAILURE = 0x03
    TIMEOUT = 0x04
    NOT_SUPPORTED = 0x05


class ReplyError(Exception):
    """A reply that is not a success for its request."""

    def __init__(self, reason: str, detail: str = "") -> None:
        """Record why: busy, failure, timeout, not_supported or mismatch."""
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


@dataclass(frozen=True)
class Packet:
    """One request or reply."""

    command: int
    args: bytes = b""
    status: int = Status.NEW
    transaction_id: int = TRANSACTION_ID
    remaining: int = 0
    data_size: int = field(default=-1)

    def __post_init__(self) -> None:
        """Reject arguments the fixed report cannot carry."""
        if len(self.args) > MAX_ARGS:
            raise ValueError(f"{len(self.args)} args, max {MAX_ARGS}")
        if not 0 <= self.command <= 0xFFFF:
            raise ValueError(f"command {self.command:#x} is not 16-bit")
        if self.data_size < 0:
            object.__setattr__(self, "data_size", len(self.args))

    def encode(self) -> bytes:
        """Return the 90 wire bytes, checksum included."""
        body = bytearray(WIRE_SIZE)
        body[0] = self.status
        body[1] = self.transaction_id
        body[2:4] = self.remaining.to_bytes(2, "little")
        body[5] = self.data_size
        body[6] = self.command >> 8
        body[7] = self.command & 0xFF
        body[8 : 8 + len(self.args)] = self.args
        body[CRC_OFFSET] = checksum(body)
        return bytes(body)

    @classmethod
    def decode(cls, wire: bytes) -> "Packet":
        """Parse 90 wire bytes."""
        if len(wire) != WIRE_SIZE:
            raise ValueError(f"report is {len(wire)} bytes, want {WIRE_SIZE}")
        return cls(
            command=(wire[6] << 8) | wire[7],
            args=bytes(wire[8:88]),
            status=wire[0],
            transaction_id=wire[1],
            remaining=int.from_bytes(wire[2:4], "little"),
            data_size=wire[5],
        )

    def check_reply(self, reply: "Packet") -> None:
        """Raise ReplyError unless reply is a success for this request."""
        if (reply.command, reply.transaction_id) != (self.command, self.transaction_id):
            raise ReplyError(
                "mismatch",
                f"reply {reply.command:#06x}/{reply.transaction_id:#04x}",
            )
        if (
            reply.remaining != self.remaining
            and self.command not in REMAINING_MAY_DIFFER
        ):
            raise ReplyError("mismatch", f"remaining {reply.remaining}")
        try:
            status = Status(reply.status)
        except ValueError:
            raise ReplyError("mismatch", f"status {reply.status:#04x}") from None
        if status is not Status.OK:
            raise ReplyError(status.name.lower())


def checksum(wire: bytes | bytearray) -> int:
    """XOR of bytes 2..87, as OpenRazer and razer-ctl compute it."""
    crc = 0
    for byte in wire[2:CRC_OFFSET]:
        crc ^= byte
    return crc
