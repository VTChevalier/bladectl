# Architecture

## Scope

bladectl sends EC commands to a Razer Blade laptop over USB HID feature reports on Linux. It
holds no policy: a consumer decides when to change mode or fan settings.

## Modules

| Module | Owns |
|---|---|
| `packet` | the 90-byte report, checksum, reply classification |
| `hidraw` | device discovery in sysfs, feature-report transport, retry policy |
| `ec` | decoding each read query into a `State` |
| `models` | profile files in `profiles/`, looked up by USB id |
| `control` | planning, checking, sending and reading back writes; restore |
| `cli` | the `bladectl` command |

## Protocol

Derived from razer-ctl v0.9.8 (`librazer/src/packet.rs`, `command.rs`, `device.rs`,
`retry.rs`; MIT).

- **Report:** 90 bytes: status, transaction id `0x1F`, remaining packets (u16 little-endian),
  protocol type, data size, command class, command id, 80 argument bytes, checksum (XOR of
  bytes 2-87) and one reserved byte. On hidraw it is feature report 0, so the buffer carries
  a leading zero byte (91 bytes).
- **Exchange:** set the feature report, wait 2 ms, get the reply. A reply must echo the
  command and transaction id; remaining packets must match except for `0x0792`, `0x078F`,
  `0x0D85` and `0x078C`.
- **Status:** `0x02` ok, `0x01` busy, `0x03` failure, `0x04` timeout, `0x05` not supported.
- **Retries:** up to 5 attempts; busy and timeout after 20 ms, failure and mismatch after
  500 ms; not supported is final.
- **Device:** the Razer node on USB interface 0 is preferred; each process takes an
  exclusive `flock` on the node.

| Read | Command | Arguments | Reply |
|---|---|---|---|
| mode, fan mode | `0x0D82` | `0, zone, 0, 0` | `[_, zone, mode, fan]`; zones 1 and 2 must agree |
| CPU / GPU level | `0x0D87` | `0, cluster, 0` | `[_, cluster, level]`; cluster 1 CPU, 2 GPU |
| fan set point | `0x0D81` | `0, zone, 0` | `[_, zone, rpm / 100]` |
| fan speed | `0x0D88` | `0, zone, 0` | `[_, zone, rpm / 100]` |
| Max Fan | `0x078F` | `0` | bit `0x02` of the first byte |
| EC temperatures | `0x0D85` | `0, 0, 0` | `[2, cpu, gpu]` in °C; 0 or 255 is no sensor |
| power source | `0x078C` | `0, 0` | charger level code; 0 on battery |

The fan speed read occasionally reports one bogus zone (razer-ctl measured about 3 in 10
sparse reads on `0x029F`); consumers should filter single outliers.

| Write | Command | Arguments | Read back by |
|---|---|---|---|
| mode, fan mode | `0x0D02` | `1, zone, mode, fan`, zones 1 then 2 | `0x0D82` |
| CPU / GPU level | `0x0D07` | `1, cluster, level`; only in Custom | `0x0D87` |
| Max Fan | `0x070F` | the `0x078F` byte with only bit `0x02` changed; only in Custom | `0x078F` |
| fan set point | `0x0D01` | `0, zone, rpm / 100`, zones 1 then 2; manual fan mode | `0x0D81` |

The first three match the vendor's own traffic captured on a Blade 16 (2023) (razer-ctl
`data/README.md`); the set point follows razer-ctl's `set_fan_rpm`, measured on `0x029F`
(the vendor sends `1` as its first argument). A write must echo its arguments (razer-ctl
`_send_command`). Leaving Custom clears Max Fan, and the levels stay stored outside Custom:
they read back when Custom is entered again, but the GPU's power limit follows only a level
sent after the mode, so entering Custom always sends both (decision 006).

## Model profiles

A profile is data: USB vendor and product ID, DMI product match, supported commands, allowed
values, forbidden combinations, the evidence each entry rests on, and a tier. For writes it
names the allowed modes and levels, the modes that take Max Fan and a manual fan, the fan's
RPM range, and the safe settings that `restore` puts back. A forbidden combination lists
values per setting (`perf_mode`, `fan_mode`, `cpu_level`, `gpu_level`, `max_fan`) and
matches a state that has one of each.

| Tier | Meaning | Writes |
|---|---|---|
| `supported` | tested by the maintainer | allowed |
| `community` | tested by a contributor on that model | allowed |
| `experimental` | generated from the user's own evidence | only with `--experimental` |

Experimental profiles come from read-only probes and from USB captures of the vendor's
software on the same machine. Values are limited to those observed.

## Safety

A change is planned before anything is sent (`control.plan`, a pure function):

1. The target is checked against the profile: each value allowed, Max Fan and a manual fan
   only in the modes that take them, a set point a multiple of 100 within the RPM range and
   not below the fans' current speed (unless the caller passes `below_auto`), and the target
   itself not forbidden.
2. The writes are ordered so that the state after every single write is allowed: Max Fan off
   while still in Custom, the mode, the levels in whichever order avoids a forbidden pair,
   Max Fan on, the set point. Entering Custom applies the stored levels, so a stored
   forbidden pair refuses the change. From a forbidden state the first write leaves it. If
   no order works, the change is refused and nothing is sent.
3. Each write is sent with the retry policy above, then read back, once more after 200 ms;
   a write the EC acknowledged and ignored is sent again, up to three times.
4. When a write never shows, or the EC refuses it, the profile's safe settings are restored
   (Silent, automatic fan, Max Fan off on the supported model) and the error names whether
   the restore held. When the settings don't read, `restore` writes the safe mode without a
   plan. `--dry-run` reads the state and prints the plan without writing.
