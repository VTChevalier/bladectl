# AGENTS.md: bladectl

Repository instructions for AI coding agents. The engineering standard is Cadence's
repository standard; this file adds only what is specific to bladectl.

## Purpose

A Linux library and CLI for the embedded controller (EC) of Razer Blade laptops: performance
mode, CPU and GPU power levels, fan set point and RPM, Max Fan. It is general-purpose and
public.

**Not responsible for:** policy (schedules, temperature targets, workload awareness), CPU or
GPU voltage and clock tuning, lighting, or any vendor service. Consumers own policy and pin a
bladectl commit.

## Rules

- **Safety first.** Every write is allowed by the model profile, read back and verified; a
  failed write restores firmware defaults. `--dry-run` prints writes without sending them.
  Forbidden combinations in a profile are refused, never overridable.
- **Tiers.** `supported` (maintainer-tested), `community` (contributor-tested), `experimental`
  (generated from a user's own evidence; writes need `--experimental`). Never promote a tier
  without the testing it names. An unknown device without a profile is refused.
- **Evidence only.** A command or value enters a profile only from observed vendor-tool
  traffic or a verified upstream source, cited in the profile. Never guess.
- **Provenance.** Protocol code derived from razer-ctl keeps its MIT notice and cites the
  upstream file it follows. Copy no code from proprietary vendor software.
- **Privacy.** Commit nothing from a contributor's environment: hostnames, addresses, domains,
  usernames, paths or raw logs. Captures are reduced to protocol bytes.
- **Trademark.** "Razer" stays out of package, module and command names.
- **Writing.** Documentation and commit messages are professional and impersonal. Never quote
  conversations or prompts; state requirements as requirements.

## Commands

```sh
bash tests/gate.sh   # the regression gate; must pass before a change is proposed
```

## Paths

| Path | What |
|---|---|
| `src/bladectl/` | the package, imported as `bladectl.<module>` |
| `tests/` | one suite per module, recorded captures, `gate.sh` |
| `docs/` | `architecture.md`, `development.md`, `decisions.md` |

## Review

Every change lands through a pull request to `main`: the gate passes in CI, and the change
receives a code review for correctness and the rules above before merge. Agents never merge.
