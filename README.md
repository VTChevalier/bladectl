# bladectl

Linux control of the embedded controller in Razer Blade laptops: performance mode, CPU and GPU power levels, fan speed and Max Fan, over USB HID (`/dev/hidraw`). One Python package and CLI, standard library only.

**Status:** early development: reads, and checked writes of mode, CPU and GPU level, Max Fan and the fan set point on the supported model.

Not affiliated with or endorsed by Razer Inc. "Razer" and "Blade" are trademarks of Razer Inc., used only to identify compatible hardware.

## Supported models

| Model | USB ID | Tier |
| --- | --- | --- |
| Blade 16 (2023), RZ09-0483 | `1532:029F` | supported |

Other models can be described by a profile in the `community` or `experimental` tier; they are not supported. Experimental profiles require `--experimental` for any write, at the user's own risk. See [architecture](docs/architecture.md#model-profiles).

## Requirements

Linux, Python ≥ 3.13, and read/write access to the laptop's hidraw device (a udev rule is provided).

## Install and use

```sh
pipx install git+https://github.com/VTChevalier/bladectl
sudo bladectl state
```

| Command | Does |
|---|---|
| `bladectl devices` | list Razer hidraw nodes and each model's tier |
| `bladectl state [--json]` | read mode, CPU/GPU levels, fans, Max Fan, EC temperatures; exit 2 if a read failed |
| `bladectl probe [--json]` | send each known read command once and report whether the model answers |
| `bladectl set KEY=VALUE... [--dry-run] [--json]` | change `mode` (`silent`, `balanced`, `custom`), `cpu` and `gpu` level and `max-fan` (Custom only) or `fan` (`auto` or an RPM) |
| `bladectl restore [--dry-run] [--json]` | Silent, automatic fan, Max Fan off |

```sh
sudo bladectl set mode=custom cpu=medium gpu=high max-fan=on --dry-run
sudo bladectl restore
```

Every write is planned before it is sent: its values must be in the model's profile, and no
state after a single write may match a forbidden combination (on the Blade 16, CPU level
Boost or Overclock with GPU level High). Each write is read back and sent again if the EC
ignored it; a write that never shows restores Silent. Unset keys keep the current mode and
levels, and the fan returns to auto unless `fan=RPM` is given. A manual set point may only
raise the fans: in manual mode the EC holds the set point and does not follow heat.
`--below-auto` allows a lower one for a supervised test that watches temperatures. Exit
codes: 0 ok, 1 error or refused (nothing sent), 2 a read failed, 3 a write failed and Silent
was restored, 4 restoring failed too.

## Documentation

- [docs/architecture.md](docs/architecture.md): design, protocol, model profiles, safety
- [docs/development.md](docs/development.md): developing, testing, releasing
- [docs/decisions.md](docs/decisions.md): settled decisions
- [AGENTS.md](AGENTS.md): instructions for AI coding agents
- [CHANGELOG.md](CHANGELOG.md)

## License

MIT, see [LICENSE](LICENSE). The protocol implementation is derived from [razer-ctl](https://github.com/sqmagellan/razer-ctl) (MIT).
