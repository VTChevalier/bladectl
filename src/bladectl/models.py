"""Model profiles shipped with bladectl, looked up by USB id."""

import json
from dataclasses import dataclass
from importlib import resources

TIERS = ("supported", "community", "experimental")


@dataclass(frozen=True)
class Profile:
    """A model's tier and the commands it is known to accept."""

    name: str
    model: str
    vid: int
    pid: int
    tier: str
    reads: frozenset
    writes: frozenset
    forbidden: tuple


def load(text: str) -> Profile:
    """Parse and validate one profile file."""
    data = json.loads(text)
    if data.get("format") != "bladectl-profile/1":
        raise ValueError(f"unknown profile format {data.get('format')!r}")
    if data["tier"] not in TIERS:
        raise ValueError(f"unknown tier {data['tier']!r}")
    return Profile(
        name=data["name"],
        model=data["model"],
        vid=int(data["vid"], 16),
        pid=int(data["pid"], 16),
        tier=data["tier"],
        reads=frozenset(int(c, 16) for c in data["reads"]),
        writes=frozenset(int(c, 16) for c in data["writes"]),
        forbidden=tuple(data.get("forbidden", [])),
    )


def find(vid: int, pid: int) -> Profile | None:
    """The shipped profile for this device, if any."""
    path = resources.files("bladectl") / "profiles" / f"{vid:04x}-{pid:04x}.json"
    if not path.is_file():
        return None
    return load(path.read_text())
