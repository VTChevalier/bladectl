"""Write the EC: plan a change as single writes, check, send, read back.

A change is planned before anything is sent. Every write must be allowed by
the model's profile, and the settings the EC holds after each single write
must not match a forbidden combination; when no order of the writes avoids
one, the change is refused. Each write is read back: one the EC acknowledged
and ignored is sent again, and one that never shows restores the profile's
safe settings. The commands follow razer-ctl v0.9.8 `librazer/src/command.rs`
(MIT) and the vendor capture in its `data/README.md`.
"""

import itertools
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace

from bladectl import ec
from bladectl.ec import MAX_FAN_BIT, CpuLevel, FanMode, GpuLevel, PerfMode
from bladectl.hidraw import Transport, send
from bladectl.models import Profile
from bladectl.packet import Packet, ReplyError

WRITE_ATTEMPTS = 3  # sends of one write before it counts as not applied
REREAD_DELAY = 0.2  # razer-ctl confirm_perf_mode re-reads once after 200 ms
RESEND_DELAY = 1.0
CLUSTERS = {"cpu_level": (1, CpuLevel), "gpu_level": (2, GpuLevel)}
COMMANDS = {
    "mode": 0x0D02,
    "cpu_level": 0x0D07,
    "gpu_level": 0x0D07,
    "max_fan": 0x070F,
    "fan_rpm": 0x0D01,
}
NEEDS_CUSTOM = ("cpu_level", "gpu_level", "max_fan")
Sleep = Callable[[float], None]


class Refused(Exception):
    """A change the profile does not allow; nothing was sent."""


class NotApplied(Exception):
    """A write the EC acknowledged but did not show after every attempt."""


class WriteFailed(Exception):
    """A change that failed part way; restored says if the safe state held."""

    def __init__(self, cause: Exception, restore_error: Exception | None) -> None:
        """Record the failure and the outcome of the restore that followed."""
        self.cause = cause
        self.restored = restore_error is None
        outcome = (
            "the safe settings were restored"
            if self.restored
            else f"restoring the safe settings failed too: {restore_error}"
        )
        super().__init__(f"{cause}; {outcome}")


@dataclass(frozen=True)
class Settings:
    """What bladectl writes, by name; the levels act only in Custom."""

    perf_mode: str
    fan_mode: str = "auto"
    cpu_level: str | None = None
    gpu_level: str | None = None
    max_fan: bool = False
    fan_rpm: int | None = None  # the manual set point; None in auto

    def as_dict(self) -> dict:
        """Plain dict, for JSON and the forbidden check."""
        return asdict(self)

    def describe(self) -> str:
        """The settings in words."""
        parts = [self.perf_mode]
        if self.perf_mode == "custom":
            parts += [f"cpu {self.cpu_level}", f"gpu {self.gpu_level}"]
        parts.append(f"max fan {'on' if self.max_fan else 'off'}")
        fan = "auto" if self.fan_mode == "auto" else f"manual {self.fan_rpm} RPM"
        parts.append(f"fan {fan}")
        return ", ".join(parts)


@dataclass(frozen=True)
class Step:
    """One write and the settings the EC holds once it has landed."""

    kind: str  # one of COMMANDS
    value: object
    after: Settings

    def describe(self) -> str:
        """The write in words."""
        match self.kind:
            case "mode":
                return f"mode {self.value[0]}, fan {self.value[1]}"
            case "max_fan":
                return f"max fan {'on' if self.value else 'off'}"
            case "fan_rpm":
                return f"fan set point {self.value} RPM"
            case _:
                return f"{self.kind.replace('_', ' ')} {self.value}"


def read_settings(transport: Transport) -> tuple[Settings, int]:
    """The EC's settings and the faster fan's measured speed in RPM."""
    perf, fan = ec.perf_mode(transport)
    levels = {
        name: kind(ec.level(transport, cluster)).name.lower()
        for name, (cluster, kind) in CLUSTERS.items()
    }
    manual = fan is FanMode.MANUAL
    settings = Settings(
        perf_mode=perf.name.lower(),
        fan_mode=fan.name.lower(),
        max_fan=ec.max_fan(transport),
        fan_rpm=ec.fan_rpm(transport, 1, actual=False) if manual else None,
        **levels,
    )
    speed = max(ec.fan_rpm(transport, zone, actual=True) for zone in (1, 2))
    return settings, speed


def _check(
    current: Settings,
    target: Settings,
    profile: Profile,
    fan_now: int,
    below_auto: bool,
) -> None:
    if not profile.writes:
        raise Refused(f"{profile.name} has no write commands")
    allowed = profile.allowed
    if target.perf_mode not in allowed["perf_mode"]:
        raise Refused(f"mode {target.perf_mode} is not allowed on {profile.name}")
    if target.perf_mode == "custom":
        for name in CLUSTERS:
            value = getattr(target, name)
            if value not in allowed[name]:
                label = name.replace("_", " ")
                raise Refused(f"{label} {value} is not allowed on {profile.name}")
    if target.max_fan and target.perf_mode not in allowed["max_fan_in"]:
        raise Refused(f"max fan is not allowed in {target.perf_mode}")
    if target.fan_mode == "manual":
        if target.perf_mode not in allowed["manual_fan_in"]:
            raise Refused(f"a manual fan is not allowed in {target.perf_mode}")
        low, high = profile.fan_rpm
        rpm = target.fan_rpm
        if rpm is None or not low <= rpm <= high or rpm % 100:
            raise Refused(
                f"fan set point {rpm} is not a multiple of 100 in {low}-{high}"
            )
        unchanged = current.fan_mode == "manual" and current.fan_rpm == rpm
        # In manual the EC holds the set point and does not raise the fans
        # with heat, so a set point is only ever a floor above their speed.
        if rpm < fan_now and not unchanged and not below_auto:
            raise Refused(
                f"fan set point {rpm} is below the fans' {fan_now} RPM: a manual "
                "set point does not follow heat, so it may only raise them"
            )
    elif target.fan_mode != "auto" or target.fan_rpm is not None:
        raise Refused("a fan set point needs the manual fan mode")
    if profile.is_forbidden(target.as_dict()):
        raise Refused(f"{target.describe()} is forbidden on {profile.name}")


def _writes(current: Settings, target: Settings) -> list[tuple[str, object, bool]]:
    """The writes target needs as (kind, value, optional), preferred order."""
    writes = []
    if current.max_fan and not target.max_fan:
        # Off while still in Custom. Leaving Custom also clears it (razer-ctl
        # state.rs), so the write may be dropped to leave a forbidden state.
        writes.append(("max_fan", False, target.perf_mode != "custom"))
    mode = (target.perf_mode, target.fan_mode)
    is_mode_sent = (current.perf_mode, current.fan_mode) != mode
    if is_mode_sent:
        writes.append(("mode", mode, False))
    if target.perf_mode == "custom":
        for name in CLUSTERS:
            # A stored level reads back in Custom without raising the GPU's
            # power limit; only a level sent after the mode does (decision 006).
            if is_mode_sent or getattr(current, name) != getattr(target, name):
                writes.append((name, getattr(target, name), False))
    if target.max_fan and not current.max_fan:
        writes.append(("max_fan", True, False))
    if target.fan_mode == "manual" and current.fan_rpm != target.fan_rpm:
        writes.append(("fan_rpm", target.fan_rpm, False))
    return writes


def _matches(settings: Settings, target: Settings) -> bool:
    keys = ["perf_mode", "fan_mode", "max_fan"]
    if target.perf_mode == "custom":
        keys += list(CLUSTERS)
    if target.fan_mode == "manual":
        keys.append("fan_rpm")
    return all(getattr(settings, k) == getattr(target, k) for k in keys)


def _simulate(
    current: Settings, target: Settings, order: tuple, profile: Profile
) -> list[Step] | None:
    """The steps of one order, or None if a state on the way is not allowed."""
    state, steps = current, []
    for kind, value, _ in order:
        if kind in NEEDS_CUSTOM and state.perf_mode != "custom":
            return None
        if kind == "fan_rpm" and state.fan_mode != "manual":
            return None
        if kind == "mode":
            perf, fan = value
            state = replace(
                state,
                perf_mode=perf,
                fan_mode=fan,
                max_fan=state.max_fan and perf == "custom",
                fan_rpm=state.fan_rpm if fan == "manual" else None,
            )
        else:
            state = replace(state, **{kind: value})
        if profile.is_forbidden(state.as_dict()):
            return None
        steps.append(Step(kind, value, state))
    return steps if _matches(state, target) else None


def plan(
    current: Settings,
    target: Settings,
    profile: Profile,
    fan_now: int = 0,
    *,
    below_auto: bool = False,
) -> list[Step]:
    """Order the writes that take current to target, or refuse.

    Raises:
        Refused: a value the profile does not allow, a manual set point
            below the fans' speed, or no order of the writes that keeps
            every state after a single write out of the forbidden ones.
    """
    _check(current, target, profile, fan_now, below_auto)
    writes = _writes(current, target)
    orders = itertools.permutations(writes)
    if any(optional for _, _, optional in writes):
        required = [w for w in writes if not w[2]]
        orders = itertools.chain(orders, itertools.permutations(required))
    for order in orders:
        steps = _simulate(current, target, order, profile)
        if steps is not None:
            missing = {COMMANDS[s.kind] for s in steps} - profile.writes
            if missing:
                names = ", ".join(f"{c:#06x}" for c in sorted(missing))
                raise Refused(f"{profile.name} does not allow {names}")
            return steps
    raise Refused(
        f"no safe order of writes takes {current.describe()} to "
        f"{target.describe()}: each passes a forbidden combination or needs "
        "Custom where the EC is not in it"
    )


def packets(transport: Transport, step: Step) -> list[Packet]:
    """The reports one step sends; Max Fan reads its byte first."""
    match step.kind:
        case "mode":
            perf, fan = step.value
            mode, fan_mode = PerfMode[perf.upper()], FanMode[fan.upper()]
            return [Packet(0x0D02, bytes([1, z, mode, fan_mode])) for z in (1, 2)]
        case "cpu_level" | "gpu_level":
            cluster, kind = CLUSTERS[step.kind]
            return [Packet(0x0D07, bytes([1, cluster, kind[step.value.upper()]]))]
        case "max_fan":
            # 0x070f writes the whole power mode control byte; keep the
            # bits Max Fan does not own (razer-ctl send_max_fan_speed_mode).
            byte = send(transport, Packet(0x078F, bytes([0]))).args[0]
            byte = byte | MAX_FAN_BIT if step.value else byte & ~MAX_FAN_BIT
            return [Packet(0x070F, bytes([byte]))]
        case "fan_rpm":
            return [Packet(0x0D01, bytes([0, z, step.value // 100])) for z in (1, 2)]
    raise ValueError(f"unknown write {step.kind!r}")


def _read(transport: Transport, step: Step) -> object:
    match step.kind:
        case "mode":
            try:
                perf, fan = ec.perf_mode(transport)
            except ReplyError as error:
                if error.reason != "mismatch":  # zones that differ: not yet
                    raise
                return None
            return (perf.name.lower(), fan.name.lower())
        case "cpu_level" | "gpu_level":
            cluster, kind = CLUSTERS[step.kind]
            raw = ec.level(transport, cluster)
            try:
                return kind(raw).name.lower()
            except ValueError:
                return raw
        case "max_fan":
            return ec.max_fan(transport)
        case "fan_rpm":
            rpms = {ec.fan_rpm(transport, z, actual=False) for z in (1, 2)}
            return rpms.pop() if len(rpms) == 1 else None
    raise ValueError(f"unknown write {step.kind!r}")


def _shows(transport: Transport, step: Step, sleep: Sleep) -> bool:
    if _read(transport, step) == step.value:
        return True
    sleep(REREAD_DELAY)
    return _read(transport, step) == step.value


def execute(transport: Transport, steps: list[Step], sleep: Sleep = time.sleep) -> None:
    """Send each step and read it back; send an ignored one again.

    Raises:
        NotApplied: a step that still did not show after WRITE_ATTEMPTS.
        ReplyError: the EC refused a write or did not echo it.
    """
    for step in steps:
        for attempt in range(WRITE_ATTEMPTS):
            if attempt:
                sleep(RESEND_DELAY)
            for packet in packets(transport, step):
                reply = send(transport, packet, sleep)
                if not reply.args.startswith(packet.args):  # razer-ctl echo check
                    raise ReplyError("mismatch", f"{packet.command:#06x} not echoed")
            if _shows(transport, step, sleep):
                break
        else:
            raise NotApplied(
                f"{step.describe()}: acknowledged {WRITE_ATTEMPTS} times, "
                f"reads {_read(transport, step)!r}"
            )


def _writable(profile: Profile, experimental: bool) -> None:
    if profile.tier == "experimental" and not experimental:
        raise Refused(f"{profile.name} is experimental: writes need --experimental")


def _finish(transport: Transport, target: Settings) -> Settings:
    final, _ = read_settings(transport)
    if not _matches(final, target):
        raise NotApplied(f"reads {final.describe()}, wanted {target.describe()}")
    return final


def _restore_unread(
    transport: Transport, profile: Profile, sleep: Sleep
) -> tuple[list[Step], Settings]:
    """Write the safe mode without a plan, for an EC whose settings don't read.

    Leaving Custom clears Max Fan, so the mode alone is the safe state; the
    levels, which may be what doesn't read, act only in Custom.
    """
    safe = profile.restore
    if COMMANDS["mode"] not in profile.writes:
        raise Refused(f"{profile.name} does not allow {COMMANDS['mode']:#06x}")
    target = Settings(safe["perf_mode"], safe["fan_mode"], max_fan=safe["max_fan"])
    step = Step("mode", (target.perf_mode, target.fan_mode), target)
    execute(transport, [step], sleep)
    if ec.max_fan(transport) != target.max_fan:
        raise NotApplied(f"max fan is not {'on' if target.max_fan else 'off'}")
    return [step], target


def restore(
    transport: Transport,
    profile: Profile,
    *,
    dry_run: bool = False,
    experimental: bool = False,
    sleep: Sleep = time.sleep,
) -> tuple[list[Step], Settings]:
    """Put the profile's safe settings back (Silent, auto fan, Max Fan off).

    Settings that don't read (zones that differ, an unknown byte) don't stop
    it: the safe mode is then written without a plan. A dry run raises.

    Returns:
        The steps planned and the settings read after them; for a dry run
        or when nothing differs, the current settings.
    """
    _writable(profile, experimental)
    try:
        current, fan_now = read_settings(transport)
    except (ReplyError, ValueError):
        if dry_run:
            raise
        return _restore_unread(transport, profile, sleep)
    safe = profile.restore
    target = replace(
        current,
        perf_mode=safe["perf_mode"],
        fan_mode=safe["fan_mode"],
        max_fan=safe["max_fan"],
        fan_rpm=None,
    )
    steps = plan(current, target, profile, fan_now)
    if dry_run or not steps:
        return steps, current
    execute(transport, steps, sleep)
    return steps, _finish(transport, target)


def apply(
    transport: Transport,
    target: Settings,
    profile: Profile,
    *,
    dry_run: bool = False,
    experimental: bool = False,
    below_auto: bool = False,
    sleep: Sleep = time.sleep,
) -> tuple[list[Step], Settings]:
    """Plan and send a change; after a failed write, restore the safe state.

    A manual set point below the fans' speed is refused unless below_auto:
    the EC then holds it whatever the heat, so the caller must watch the
    temperatures and restore.

    Returns:
        The steps planned and the settings read after them; for a dry run
        or when nothing differs, the current settings.

    Raises:
        Refused: the change is not allowed; nothing was sent.
        WriteFailed: a write failed; `restored` says if the safe state held.
    """
    _writable(profile, experimental)
    try:
        current, fan_now = read_settings(transport)
    except ValueError as error:  # a mode or level byte bladectl cannot name
        raise Refused(f"cannot read the EC's settings: {error}") from error
    steps = plan(current, target, profile, fan_now, below_auto=below_auto)
    if dry_run or not steps:
        return steps, current
    try:
        execute(transport, steps, sleep)
        return steps, _finish(transport, target)
    except (NotApplied, ReplyError, OSError, ValueError) as error:
        try:
            restore(transport, profile, experimental=True, sleep=sleep)
        except (Refused, NotApplied, ReplyError, OSError, ValueError) as again:
            raise WriteFailed(error, again) from error
        raise WriteFailed(error, None) from error
