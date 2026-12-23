"""Model profiles shipped with bladectl, looked up by USB id."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from importlib import resources

from bladectl.ec import CpuLevel, FanMode, GpuLevel, PerfMode

TIERS = ("supported", "community", "experimental")
# The settings a forbidden combination or the restore state may name, and
# the values each may take.
VALUES = {
    "perf_mode": frozenset(m.name.lower() for m in PerfMode),
    "fan_mode": frozenset(m.name.lower() for m in FanMode),
    "cpu_level": frozenset(m.name.lower() for m in CpuLevel),
    "gpu_level": frozenset(m.name.lower() for m in GpuLevel),
    "max_fan": frozenset({True, False}),
}


@dataclass(frozen=True)
class Profile:
    """A model's tier, the commands it is known to accept and their limits."""

    name: str
    model: str
    vid: int
    pid: int
    tier: str
    reads: frozenset
    writes: frozenset
    forbidden: tuple
    allowed: Mapping = field(default_factory=dict)
    restore: Mapping = field(default_factory=dict)
    fan_rpm: tuple[int, int] = (0, 0)

    def is_forbidden(self, settings: Mapping) -> bool:
        """Whether settings match one of the forbidden combinations."""
        return any(
            all(settings.get(key) in values for key, values in rule.items())
            for rule in self.forbidden
        )


def _names(data: dict, key: str, values: frozenset) -> frozenset:
    found = frozenset(data.get(key, []))
    if found - values:
        raise ValueError(f"unknown {key} {sorted(found - values)}")
    return found


def _rule(entry: dict) -> dict:
    rule = {}
    for key in entry:
        if key == "evidence":
            continue
        if key not in VALUES:
            raise ValueError(f"forbidden names unknown setting {key!r}")
        rule[key] = _names(entry, key, VALUES[key])
    if not rule:
        raise ValueError("a forbidden combination names no setting")
    return rule


def load(text: str) -> Profile:
    """Parse and validate one profile file."""
    data = json.loads(text)
    if data.get("format") != "bladectl-profile/1":
        raise ValueError(f"unknown profile format {data.get('format')!r}")
    if data["tier"] not in TIERS:
        raise ValueError(f"unknown tier {data['tier']!r}")
    writes = frozenset(int(c, 16) for c in data["writes"])
    allowed, restore, fan_rpm = {}, {}, (0, 0)
    if writes:
        spec = data["allowed"]
        modes = VALUES["perf_mode"]
        allowed = {
            "perf_mode": _names(spec, "perf_mode", modes),
            "cpu_level": _names(spec, "cpu_level", VALUES["cpu_level"]),
            "gpu_level": _names(spec, "gpu_level", VALUES["gpu_level"]),
            "max_fan_in": _names(spec, "max_fan_in", modes),
            "manual_fan_in": _names(spec, "manual_fan_in", modes),
        }
        restore = dict(data["restore"])
        if set(restore) != {"perf_mode", "fan_mode", "max_fan"}:
            raise ValueError("restore must name perf_mode, fan_mode and max_fan")
        for key, value in restore.items():
            if value not in VALUES[key]:
                raise ValueError(f"restore {key} {value!r} is unknown")
        if restore["perf_mode"] not in allowed["perf_mode"]:
            raise ValueError("the restore mode is not an allowed mode")
        fan_rpm = (data["fan_rpm"]["floor"], data["fan_rpm"]["ceiling"])
    return Profile(
        name=data["name"],
        model=data["model"],
        vid=int(data["vid"], 16),
        pid=int(data["pid"], 16),
        tier=data["tier"],
        reads=frozenset(int(c, 16) for c in data["reads"]),
        writes=writes,
        forbidden=tuple(_rule(e) for e in data.get("forbidden", [])),
        allowed=allowed,
        restore=restore,
        fan_rpm=fan_rpm,
    )


def find(vid: int, pid: int) -> Profile | None:
    """The shipped profile for this device, if any."""
    path = resources.files("bladectl") / "profiles" / f"{vid:04x}-{pid:04x}.json"
    if not path.is_file():
        return None
    return load(path.read_text())
