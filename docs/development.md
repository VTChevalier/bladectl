# Development

## Gate

`bash tests/gate.sh` runs Ruff (lint, Google docstrings, 80-column comments), a format
check, an import of every module on the runtime floor, and the unit tests. CI runs the same
gate on every pull request.

## Floor

`requires-python` is 3.13, the Python of Debian 13. CI tests on it.

## Changes

One logical change per commit, `type(scope): imperative summary`. Changes land by pull
request after the gate passes and a code review.

## Releasing

Tags are `vX.Y.Z`; the changelog follows Keep a Changelog.
