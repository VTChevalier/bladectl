# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `set --below-auto` (`apply(below_auto=True)`): a manual fan set point below the fans'
  current speed, for supervised tests; the default still refuses it (decision 005).
- Checked writes: `set` (mode, CPU and GPU level, Max Fan, fan set point) and `restore`, with
  `--dry-run`. Each change is planned so that no state after a single write matches a
  forbidden combination, every write is read back and resent if ignored, and a failed write
  restores Silent. The Blade 16 (2023) profile allows Silent, Balanced and Custom, CPU levels
  up to High and every GPU level.
- Read-only EC access over hidraw: `devices`, `state` and `probe`, with the Blade 16 (2023) profile.
- Repository structure, documentation, gate and CI.
