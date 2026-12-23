# bladectl

Linux control of the embedded controller in Razer Blade laptops: performance mode, CPU and GPU power levels, fan speed and Max Fan, over USB HID (`/dev/hidraw`). One Python package and CLI, standard library only.

**Status:** early development; reads only, no write commands yet.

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

## Documentation

- [docs/architecture.md](docs/architecture.md): design, protocol, model profiles, safety
- [docs/development.md](docs/development.md): developing, testing, releasing
- [docs/decisions.md](docs/decisions.md): settled decisions
- [AGENTS.md](AGENTS.md): instructions for AI coding agents
- [CHANGELOG.md](CHANGELOG.md)

## License

MIT, see [LICENSE](LICENSE). The protocol implementation is derived from [razer-ctl](https://github.com/sqmagellan/razer-ctl) (MIT).
