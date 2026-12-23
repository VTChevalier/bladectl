"""Read-only EC queries, decoded as razer-ctl v0.9.8 `command.rs` does."""

from dataclasses import asdict, dataclass
from enum import IntEnum

from bladectl.hidraw import Transport, send
from bladectl.packet import Packet, ReplyError


class PerfMode(IntEnum):
    """Performance mode byte (types.rs)."""

    BALANCED = 0
    PERFORMANCE = 2
    CUSTOM = 4
    SILENT = 5
    BATTERY = 6
    HYPERBOOST = 7


class FanMode(IntEnum):
    """Fan mode byte."""

    AUTO = 0
    MANUAL = 1


class CpuLevel(IntEnum):
    """CPU power level, meaningful in Custom mode."""

    LOW = 0
    MEDIUM = 1
    HIGH = 2
    BOOST = 3
    OVERCLOCK = 4


class GpuLevel(IntEnum):
    """GPU power level, meaningful in Custom mode."""

    LOW = 0
    MEDIUM = 1
    HIGH = 2


MAX_FAN_BIT = 0x02  # of the 0x078f power mode control byte


def _query(transport: Transport, command: int, args: bytes) -> bytes:
    return send(transport, Packet(command, args)).args


def perf_mode(transport: Transport) -> tuple[PerfMode, FanMode]:
    """Mode and fan mode; the two zones must agree (one re-read on a race)."""
    for _ in range(2):
        zones = []
        for zone in (1, 2):
            reply = _query(transport, 0x0D82, bytes([0, zone, 0, 0]))
            zones.append((PerfMode(reply[2]), FanMode(reply[3])))
        if zones[0] == zones[1]:
            return zones[0]
    raise ReplyError("mismatch", f"zones differ: {zones}")


def level(transport: Transport, cluster: int) -> int:
    """Raw power level of cluster 1 (CPU) or 2 (GPU)."""
    reply = _query(transport, 0x0D87, bytes([0, cluster, 0]))
    if reply[1] != cluster:
        raise ReplyError("mismatch", f"cluster {reply[1]}")
    return reply[2]


def fan_rpm(transport: Transport, zone: int, actual: bool) -> int:
    """Fan set point (0x0d81) or measured speed (0x0d88) of zone, in RPM."""
    reply = _query(transport, 0x0D88 if actual else 0x0D81, bytes([0, zone, 0]))
    if reply[1] != zone:
        raise ReplyError("mismatch", f"zone {reply[1]}")
    return reply[2] * 100


def max_fan(transport: Transport) -> bool:
    """Whether Max Fan is on: bit 0x02 of the power mode control byte."""
    return bool(_query(transport, 0x078F, bytes([0]))[0] & MAX_FAN_BIT)


def ec_temperatures(transport: Transport) -> tuple[int | None, int | None]:
    """EC CPU-side and GPU temperatures in °C; 0 or 255 means no sensor."""
    reply = _query(transport, 0x0D85, bytes([0, 0, 0]))
    if reply[0] != 2:
        raise ReplyError("mismatch", f"sensor count {reply[0]}")
    return tuple(None if b in (0, 255) else b for b in reply[1:3])


def power_source(transport: Transport) -> int:
    """Charger level code (0 on battery) from 0x078c."""
    return _query(transport, 0x078C, bytes([0, 0]))[0]


@dataclass
class State:
    """Everything `state` reports; None where the EC refused the read."""

    perf_mode: str | None = None
    fan_mode: str | None = None
    cpu_level: str | None = None
    gpu_level: str | None = None
    max_fan: bool | None = None
    fan_setpoint_rpm: list | None = None
    fan_rpm: list | None = None
    ec_cpu_c: int | None = None
    ec_gpu_c: int | None = None
    power_source: int | None = None

    def as_dict(self) -> dict:
        """Plain dict for JSON."""
        return asdict(self)


def _name(enum: type[IntEnum], value: int) -> str:
    try:
        return enum(value).name.lower()
    except ValueError:
        return f"unknown-{value}"


def read_state(transport: Transport) -> tuple[State, dict[str, str]]:
    """Read every query; return the state and {query: error} for failures."""
    state, errors = State(), {}

    def attempt(name: str, read: object) -> None:
        try:
            read()
        except (ReplyError, ValueError, OSError) as error:
            errors[name] = str(error)

    def modes() -> None:
        perf, fan = perf_mode(transport)
        state.perf_mode, state.fan_mode = perf.name.lower(), fan.name.lower()

    def levels() -> None:
        state.cpu_level = _name(CpuLevel, level(transport, 1))
        state.gpu_level = _name(GpuLevel, level(transport, 2))

    def fans() -> None:
        state.fan_setpoint_rpm = [fan_rpm(transport, z, False) for z in (1, 2)]
        state.fan_rpm = [fan_rpm(transport, z, True) for z in (1, 2)]

    def maxfan() -> None:
        state.max_fan = max_fan(transport)

    def temps() -> None:
        state.ec_cpu_c, state.ec_gpu_c = ec_temperatures(transport)

    def power() -> None:
        state.power_source = power_source(transport)

    for name, read in (
        ("mode", modes),
        ("levels", levels),
        ("fans", fans),
        ("max_fan", maxfan),
        ("temperatures", temps),
        ("power", power),
    ):
        attempt(name, read)
    return state, errors
