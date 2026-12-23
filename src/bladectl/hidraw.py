"""Find Razer EC devices in sysfs and exchange feature reports over hidraw."""

import fcntl
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from bladectl.packet import WIRE_SIZE, Packet, ReplyError

RAZER_VID = 0x1532
SYSFS = Path("/sys/class/hidraw")
MAX_ATTEMPTS = 5
BUSY_BACKOFF = 0.020
RETRY_BACKOFF = 0.500
# Timing between set and get, from razer-ctl device.rs.
BEFORE_SEND = 0.001
BEFORE_GET = 0.002


def _ioc(number: int, size: int) -> int:
    # _IOC(_IOC_READ | _IOC_WRITE, 'H', number, size) from linux/hidraw.h
    return (3 << 30) | (size << 16) | (ord("H") << 8) | number


HIDIOCSFEATURE = _ioc(0x06, WIRE_SIZE + 1)
HIDIOCGFEATURE = _ioc(0x07, WIRE_SIZE + 1)


@dataclass(frozen=True)
class Candidate:
    """A hidraw node of a Razer USB device."""

    node: str
    vid: int
    pid: int
    interface: int


def parse_hid_id(uevent: str) -> tuple[int, int] | None:
    """Return (vid, pid) from a hid uevent's HID_ID line, USB only."""
    for line in uevent.splitlines():
        if line.startswith("HID_ID="):
            bus, vid, pid = line.split("=", 1)[1].split(":")
            if int(bus, 16) == 0x03:
                return int(vid, 16), int(pid, 16)
    return None


def candidates(sysfs: Path = SYSFS) -> list[Candidate]:
    """Razer hidraw nodes, interface 0 first (razer-ctl's preference)."""
    found = []
    for entry in sorted(sysfs.glob("hidraw*")):
        device = entry / "device"
        try:
            ids = parse_hid_id((device / "uevent").read_text())
            interface = int((device / ".." / "bInterfaceNumber").read_text(), 16)
        except (OSError, ValueError):
            continue
        if ids and ids[0] == RAZER_VID:
            found.append(Candidate(f"/dev/{entry.name}", ids[0], ids[1], interface))
    return sorted(found, key=lambda c: (c.interface != 0, c.node))


class Transport(Protocol):
    """Sends one request and returns the raw reply."""

    def exchange(self, request: Packet) -> Packet:
        """Send request, return the reply report."""
        ...


class Hidraw:
    """Feature-report transport on one hidraw node, locked per process."""

    def __init__(self, node: str) -> None:
        """Open node and take an exclusive lock on it."""
        self.fd = os.open(node, os.O_RDWR)
        fcntl.flock(self.fd, fcntl.LOCK_EX)

    def close(self) -> None:
        """Release the lock and the node."""
        os.close(self.fd)

    def exchange(self, request: Packet) -> Packet:
        """Send request as report 0, then read the reply."""
        time.sleep(BEFORE_SEND)
        fcntl.ioctl(self.fd, HIDIOCSFEATURE, bytearray(b"\0" + request.encode()))
        time.sleep(BEFORE_GET)
        buffer = bytearray(WIRE_SIZE + 1)
        fcntl.ioctl(self.fd, HIDIOCGFEATURE, buffer)
        return Packet.decode(bytes(buffer[1:]))


def send(
    transport: Transport,
    request: Packet,
    sleep: Callable[[float], None] = time.sleep,
) -> Packet:
    """Send with razer-ctl's retry policy (retry.rs); return the good reply."""
    for attempt in range(MAX_ATTEMPTS):
        reply = transport.exchange(request)
        try:
            request.check_reply(reply)
            return reply
        except ReplyError as error:
            if error.reason == "not_supported" or attempt + 1 == MAX_ATTEMPTS:
                raise
            quick = error.reason in ("busy", "timeout")
            sleep(BUSY_BACKOFF if quick else RETRY_BACKOFF)
    raise AssertionError("unreachable")
