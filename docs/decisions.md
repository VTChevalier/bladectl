# Decisions

One entry per settled decision. Numbers are stable; a superseded entry is marked, never deleted.

## 001: bladectl is the EC layer only

2026-12-22. bladectl implements the EC protocol and model profiles and nothing else. Why:
policy differs per user and machine, while the protocol is shared. Forbids: schedules,
temperature loops and voltage or clock tuning in this repository. Rejected: one tool that
also replaces ThrottleStop or Afterburner. Reopen if consumers duplicate the same policy.

## 002: model support is data with tiers

2026-12-22. Models are described by profiles carrying a tier; only maintainer-tested models
are `supported`. Why: other owners can use the tool without the project claiming support it
cannot test. Forbids: per-model code paths, and writes on an unprofiled device. Rejected:
hard-coding one model. Reopen if a model needs behaviour a profile cannot express.

## 003: Python standard library only

2026-12-22. The package uses only the standard library (`fcntl` ioctls on hidraw). Why: it
installs on a stock distribution and runs as root from a system service without a venv.
Rejected: hidapi bindings, a Rust port of razer-ctl. Reopen if hidraw cannot serve a model.
