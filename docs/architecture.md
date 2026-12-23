# Architecture

## Scope

bladectl sends EC commands to a Razer Blade laptop over USB HID feature reports on Linux. It
holds no policy: a consumer decides when to change mode or fan settings.

## Protocol

To be documented with the implementation, citing the razer-ctl v0.9.8 source it follows.

## Model profiles

A profile is data: USB vendor and product ID, DMI product match, supported commands, allowed
values, forbidden combinations, the evidence each entry rests on, and a tier.

| Tier | Meaning | Writes |
|---|---|---|
| `supported` | tested by the maintainer | allowed |
| `community` | tested by a contributor on that model | allowed |
| `experimental` | generated from the user's own evidence | only with `--experimental` |

Experimental profiles come from read-only probes and from USB captures of the vendor's
software on the same machine. Values are limited to those observed.

## Safety

Every write is checked against the profile, read back and verified. A failure restores the
firmware defaults (Silent mode, automatic fan, Max Fan off on the supported model).
