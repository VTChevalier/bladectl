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


class FakeEC:
    """Transport answering like the EC; statuses scripted per command."""

    def __init__(self, **overrides: object) -> None:
        self.state = {**RECORDED, **overrides}
        self.statuses: dict[int, list[int]] = {}
        self.sent: list[tuple[int, bytes]] = []

    def exchange(self, request: Packet) -> Packet:
        self.sent.append((request.command, request.args[: request.data_size]))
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
            case _:
                args, status = [], Status.NOT_SUPPORTED
        return Packet(
            request.command,
            bytes(args),
            status=status,
            transaction_id=request.transaction_id,
            remaining=request.remaining,
        )
