# bladectl

Linux control of Razer Blade laptops' embedded controller: performance
mode, CPU and GPU power levels, fan speed and Max Fan, over USB HID
(`/dev/hidraw`). A small Python library and CLI with no dependencies
beyond the standard library.

**Status: early development.** Nothing here writes to hardware yet.

> Not affiliated with, endorsed by or supported by Razer Inc. "Razer" and
> "Blade" are trademarks of Razer Inc., used here only to name the
> hardware this tool works with.

## Supported models

| Model | USB ID | Tier |
| --- | --- | --- |
| Blade 16 (2023), RZ09-0483 | `1532:029F` | supported (tested by the maintainer) |

Every other model is unsupported. bladectl describes each laptop in a
data profile with one of three tiers:

- **supported**: tested by the maintainer.
- **community**: tested and contributed by an owner of that model.
- **experimental**: generated from your own laptop's evidence (a read-only
  probe, a USB capture of the vendor's software changing modes); writes
  need `--experimental` and are entirely at your own risk.

## Design rules

- Writes only the commands and values a profile allows; refuses a laptop
  without a profile.
- Reads every setting back after writing it; `--dry-run` prints each write
  instead of sending it.
- Restores firmware defaults when it fails.
- Profiles are built from observed behaviour (clean-room): no vendor code
  is copied.

## License

MIT, see [LICENSE](LICENSE).
