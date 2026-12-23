"""A fake EC answering from razer-ctl's recorded 0x029F state."""

from bladectl.packet import Packet, Status

# razer-ctl v0.9.8 librazer/tests/ec/0x029f-blade16-2023.json: state, replies
RECORDED = {
    "perf": [(0, 0), (0, 0)],
    "levels": {1: 1, 2: 2},
    "setpoint": {1: 0, 2: 0},
    "actual": {1: 2000, 2: 1800},
    "pmc": 0x00,
    "temps": [2, 62, 48],
    "power": [0x12, 0x12],
}
CUSTOM = 4
MAX_FAN = 0x02
WRITES = frozenset({0x0D02, 0x0D07, 0x070F, 0x0D01})


class FakeEC:
    """Transport answering like the EC; statuses scripted per command.

    Writes change the state as razer-ctl's simulator (librazer/src/sim.rs)
    models them: a mode write is per zone and leaving Custom clears Max Fan;
    Max Fan and the levels are refused outside Custom. `ignore` acknowledges
    and drops that many writes of a command; `history` keeps the state after
    every write that landed.
    """

    def __init__(self, **overrides: object) -> None:
        self.state = {**RECORDED, **overrides}
        self.state["perf"] = list(self.state["perf"])
        self.state["levels"] = dict(self.state["levels"])
        self.state["setpoint"] = dict(self.state["setpoint"])
        self.statuses: dict[int, list[int]] = {}
        self.ignore: dict[int, int] = {}
        self.sent: list[tuple[int, bytes]] = []
        self.history: list[dict] = []

    def snapshot(self) -> dict:
        s = self.state
        return {
            "perf": list(s["perf"]),
            "levels": dict(s["levels"]),
            "pmc": s["pmc"],
            "setpoint": dict(s["setpoint"]),
        }

    def _write(self, command: int, a: bytes) -> int:
        if self.ignore.get(command, 0) > 0:
            self.ignore[command] -= 1
            return Status.OK
        s = self.state
        custom = s["perf"][0][0] == CUSTOM
        match command:
            case 0x0D02:
                s["perf"][a[1] - 1] = (a[2], a[3])
                if a[2] != CUSTOM:
                    s["pmc"] &= ~MAX_FAN
            case 0x0D07:
                if not custom:
                    return Status.FAILURE
                s["levels"][a[1]] = a[2]
            case 0x070F:
                if not custom:
                    return Status.FAILURE
                s["pmc"] = a[0]
            case 0x0D01:
                s["setpoint"][a[1]] = a[2] * 100
        self.history.append(self.snapshot())
        return Status.OK

    def exchange(self, request: Packet) -> Packet:
        args_sent = request.args[: request.data_size]
        self.sent.append((request.command, args_sent))
        queued = self.statuses.get(request.command)
        status = queued.pop(0) if queued else Status.OK
        a = request.args
        s = self.state
        match request.command:
            case 0x0D82:
                perf, fan = s["perf"][a[1] - 1]
                args = [0, a[1], perf, fan]
            case 0x0D87:
                args = [0, a[1], s["levels"][a[1]]]
            case 0x0D81:
                args = [0, a[1], s["setpoint"][a[1]] // 100]
            case 0x0D88:
                args = [0, a[1], s["actual"][a[1]] // 100]
            case 0x078F:
                args = [s["pmc"]]
            case 0x0D85:
                args = s["temps"]
            case 0x078C:
                args = s["power"]
            case command if command in WRITES:
                args = list(args_sent)
                if status == Status.OK:
                    status = self._write(command, args_sent)
            case _:
                args, status = [], Status.NOT_SUPPORTED
        return Packet(
            request.command,
            bytes(args),
            status=status,
            transaction_id=request.transaction_id,
            remaining=request.remaining,
        )
