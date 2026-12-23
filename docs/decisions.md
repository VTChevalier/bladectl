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

## 004: writes are planned as single steps, each state checked

2026-12-22. A change is planned before any write is sent: the state after each single write
is computed and checked against the profile's forbidden combinations, the writes are ordered
to keep every step allowed, and every write is read back and sent again if ignored; a failed
write restores the safe settings. Manual fan set points may only raise the fans. Why: on the
maintainer's unit one combination of levels powered the laptop off under load, the levels
are written one at a time, entering Custom applies the stored levels, the EC acknowledges
some writes it ignores, and a manual set point does not follow heat. Forbids: a write path
that skips the plan, an override of a forbidden combination, and fixed write orders that
are not checked. Rejected: checking only the target, which lets a two-write change pass
through the forbidden pair; trusting the write's acknowledgement. Reopen if a model needs a
write that cannot be read back.

## 005: a set point below the fans' speed is an explicit opt-in

2026-12-23. `apply(..., below_auto=True)` and `set --below-auto` allow a manual set point
below the fans' current speed; the default still refuses it, and every other check stands.
Why: a quiet profile may hold the fans low and let the GPU's own temperature target slow it,
which can only be measured by holding them low. The EC does not raise a manual set point
with heat, so the caller owns the temperatures. Amends 004. Forbids: making it the default,
and a caller that holds a low set point without watching temperatures and restoring.

## 006: entering Custom sends both levels

2026-12-23. A change that writes the mode into Custom also writes the CPU and GPU level, even
when they read back as wanted. Why: on the Blade 16 (2023), entering Custom with GPU High
stored but not sent left the GPU's power limit at 140 W; sent, it was 175 W. The read-back is
the same in both cases, so it cannot show the difference. Amends 004. Forbids: treating a
stored level as applied when the mode is written. Reopen if a model applies stored levels.
