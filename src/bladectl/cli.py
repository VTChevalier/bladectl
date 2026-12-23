"""Command line: list devices, read the EC state, probe reads, write."""

import json
import sys

from bladectl import control, ec, hidraw, models
from bladectl.hidraw import send
from bladectl.packet import Packet, ReplyError

USAGE = """usage: bladectl <command> [options]

commands:
  devices                 list Razer hidraw nodes and their profile tier
  state [--json]          read mode, power levels, fans, Max Fan, EC temperatures
  probe [--json]          send each known read command once and report the answer
  set KEY=VALUE... [--dry-run] [--json] [--experimental] [--below-auto]
                          change the EC: mode=silent|balanced|custom,
                          cpu=low|medium|high, gpu=low|medium|high (Custom),
                          max-fan=on|off (Custom), fan=auto|RPM
  restore [--dry-run] [--json] [--experimental]
                          Silent, automatic fan, Max Fan off

A write is planned first: every value must be allowed by the model's
profile and no state after a single write may match a forbidden
combination; each write is read back, and a failed one restores Silent.
Unset keys keep the current mode and levels; the fan goes back to auto
unless fan=RPM is given, a manual set point that may only raise the fans;
--below-auto allows a lower one, which holds whatever the heat: watch the
temperatures and run restore.
Needs read/write access to the hidraw node (root, or a udev rule).

exit: 0 ok, 1 error or refused (nothing sent), 2 a read failed,
      3 a write failed and Silent was restored, 4 restoring failed too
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
SET_KEYS = ("mode", "cpu", "gpu", "max-fan", "fan")
SWITCH = {"on": True, "off": False}


class UsageError(Exception):
    """Arguments the CLI cannot use."""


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


def parse_pairs(words: list[str]) -> dict[str, str]:
    """KEY=VALUE words as a dict; each key once and known."""
    pairs = {}
    for word in words:
        key, sep, value = word.partition("=")
        if not sep or key not in SET_KEYS or key in pairs or not value:
            raise UsageError(f"bad setting {word!r}; keys: {', '.join(SET_KEYS)}")
        pairs[key] = value.lower()
    if not pairs:
        raise UsageError("set needs at least one KEY=VALUE")
    return pairs


def target_from(current: control.Settings, pairs: dict[str, str]) -> control.Settings:
    """The full target: pairs over the current mode and levels, fan auto."""
    mode = pairs.get("mode", current.perf_mode)
    if mode != "custom" and {"cpu", "gpu"} & pairs.keys():
        raise UsageError("cpu and gpu levels need mode=custom")
    if "max-fan" in pairs:
        if pairs["max-fan"] not in SWITCH:
            raise UsageError("max-fan takes on or off")
        max_fan = SWITCH[pairs["max-fan"]]
    else:
        max_fan = current.max_fan and mode == "custom"
    fan = pairs.get("fan", "auto")
    if fan != "auto" and not fan.isdigit():
        raise UsageError("fan takes auto or an RPM")
    rpm = None if fan == "auto" else int(fan)
    return control.Settings(
        perf_mode=mode,
        fan_mode="auto" if rpm is None else "manual",
        cpu_level=pairs.get("cpu", current.cpu_level),
        gpu_level=pairs.get("gpu", current.gpu_level),
        max_fan=max_fan,
        fan_rpm=rpm,
    )


def _profile(target: hidraw.Candidate) -> models.Profile:
    profile = models.find(target.vid, target.pid)
    if profile is None:
        raise control.Refused(
            f"{target.vid:04x}:{target.pid:04x} has no profile; bladectl never "
            "writes an unprofiled device"
        )
    return profile


def _report(
    node: str,
    steps: list[control.Step],
    settings: control.Settings,
    dry_run: bool,
    as_json: bool,
) -> None:
    if as_json:
        print(
            json.dumps(
                {
                    "node": node,
                    "dry_run": dry_run,
                    "steps": [
                        {"write": s.describe(), "after": s.after.as_dict()}
                        for s in steps
                    ],
                    "settings": settings.as_dict(),
                },
                indent=2,
            )
        )
        return
    if not steps:
        print(f"nothing to change: {settings.describe()}")
        return
    print("would send:" if dry_run else "sent:")
    for number, step in enumerate(steps, 1):
        print(f"  {number}. {step.describe():28} -> {step.after.describe()}")
    if not dry_run:
        print(f"reads back: {settings.describe()}")


def write(words: list[str], flags: set[str], restoring: bool) -> int:
    """Run set or restore; exit 3 or 4 when a write failed."""
    pairs = {} if restoring else parse_pairs(words)
    dry_run, experimental = "--dry-run" in flags, "--experimental" in flags
    if "--below-auto" in flags and restoring:
        raise UsageError("--below-auto applies to set only")
    device, target = _open()
    try:
        profile = _profile(target)
        if restoring:
            steps, settings = control.restore(
                device, profile, dry_run=dry_run, experimental=experimental
            )
        else:
            current, _ = control.read_settings(device)
            steps, settings = control.apply(
                device,
                target_from(current, pairs),
                profile,
                dry_run=dry_run,
                experimental=experimental,
                below_auto="--below-auto" in flags,
            )
    except control.WriteFailed as error:
        _err(str(error))
        return 3 if error.restored else 4
    except (control.NotApplied, ReplyError, OSError) as error:
        if not restoring or dry_run:
            raise
        _err(f"restoring the safe settings failed: {error}")
        return 4
    finally:
        device.close()
    _report(target.node, steps, settings, dry_run, "--json" in flags)
    return 0


READS = {"devices": devices, "state": state, "probe": probe}
WRITE_FLAGS = {"--dry-run", "--json", "--experimental", "--below-auto"}


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; exit codes are listed in USAGE."""
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help", "help"):
        print(USAGE, end="")
        return 0
    command, rest = args[0], args[1:]
    flags = {a for a in rest if a.startswith("--")}
    words = [a for a in rest if not a.startswith("--")]
    try:
        if command in READS and not words and flags <= {"--json"}:
            return READS[command]("--json" in flags)
        if command in ("set", "restore") and flags <= WRITE_FLAGS:
            if command == "restore" and words:
                raise UsageError("restore takes no settings")
            return write(words, flags, command == "restore")
        raise UsageError(f"unknown arguments {' '.join(args)!r}")
    except UsageError as error:
        _err(f"{error}; see bladectl --help")
        return 1
    except (control.Refused, control.NotApplied) as error:
        _err(f"refused: {error}" if isinstance(error, control.Refused) else str(error))
        return 1
    except (OSError, LookupError, ReplyError, ValueError) as error:
        _err(str(error))
        return 1


if __name__ == "__main__":
    sys.exit(main())
