"""Command line: list devices, read the EC state, probe read commands."""

import json
import sys

from bladectl import ec, hidraw, models
from bladectl.hidraw import send
from bladectl.packet import Packet, ReplyError

USAGE = """usage: bladectl <command> [--json]

commands:
  devices   list Razer hidraw nodes and their profile tier
  state     read mode, power levels, fans, Max Fan, EC temperatures
  probe     send each known read command once and report the answer

bladectl only reads; it sends no write commands. Needs read/write access
to the hidraw node (root, or a udev rule).
"""

# Read commands probe sends, with the arguments razer-ctl uses.
PROBES = {
    0x0D82: bytes([0, 1, 0, 0]),
    0x0D87: bytes([0, 1, 0]),
    0x0D81: bytes([0, 1, 0]),
    0x0D88: bytes([0, 1, 0]),
    0x078F: bytes([0]),
    0x0D85: bytes([0, 0, 0]),
    0x078C: bytes([0, 0]),
    0x0084: bytes([0, 0]),
}


def _err(message: str) -> None:
    print(f"bladectl: {message}", file=sys.stderr)


def _open() -> tuple[hidraw.Hidraw, hidraw.Candidate]:
    found = hidraw.candidates()
    if not found:
        raise LookupError("no Razer hidraw device found")
    target = found[0]
    return hidraw.Hidraw(target.node), target


def devices(as_json: bool) -> int:
    """List candidate nodes with their profile tier."""
    rows = []
    for c in hidraw.candidates():
        profile = models.find(c.vid, c.pid)
        rows.append(
            {
                "node": c.node,
                "usb_id": f"{c.vid:04x}:{c.pid:04x}",
                "interface": c.interface,
                "tier": profile.tier if profile else "unprofiled",
                "model": profile.name if profile else None,
            }
        )
    if as_json:
        print(json.dumps(rows, indent=2))
    else:
        for row in rows:
            line = f"{row['node']}  {row['usb_id']}  interface {row['interface']}"
            print(f"{line}  {row['tier']}  {row['model'] or ''}".rstrip())
    return 0 if rows else 1


def state(as_json: bool) -> int:
    """Print the EC state; exit 2 if some reads failed."""
    device, target = _open()
    try:
        result, errors = ec.read_state(device)
    finally:
        device.close()
    data = result.as_dict()
    if as_json:
        print(json.dumps({"node": target.node, **data, "errors": errors}, indent=2))
    else:
        for key, value in data.items():
            print(f"{key:18} {value}")
        for name, problem in errors.items():
            _err(f"{name}: {problem}")
    return 2 if errors else 0


def probe(as_json: bool) -> int:
    """Send each read command once and report works / not_supported / error."""
    device, target = _open()
    results = {}
    try:
        for command, args in PROBES.items():
            try:
                reply = send(device, Packet(command, args))
                results[f"{command:#06x}"] = {
                    "support": "works",
                    "reply": list(reply.args[: max(reply.data_size, 4)]),
                }
            except ReplyError as error:
                results[f"{command:#06x}"] = {"support": error.reason}
    finally:
        device.close()
    if as_json:
        print(
            json.dumps(
                {
                    "node": target.node,
                    "usb_id": f"{target.vid:04x}:{target.pid:04x}",
                    "results": results,
                },
                indent=2,
            )
        )
    else:
        for command, result in results.items():
            print(f"{command}  {result['support']:14} {result.get('reply', '')}")
    return 0


COMMANDS = {"devices": devices, "state": state, "probe": probe}


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; exit 0 ok, 1 error, 2 degraded."""
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help", "help"):
        print(USAGE, end="")
        return 0
    command = COMMANDS.get(args[0])
    flags = set(args[1:])
    if command is None or flags - {"--json"}:
        _err(f"unknown arguments {' '.join(args)!r}; see bladectl --help")
        return 1
    try:
        return command("--json" in flags)
    except (OSError, LookupError) as error:
        _err(str(error))
        return 1


if __name__ == "__main__":
    sys.exit(main())
