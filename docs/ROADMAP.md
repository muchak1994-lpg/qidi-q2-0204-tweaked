# Roadmap

- **Done:** the modules in [FIXES.md](FIXES.md) build from the official packages and match a tested printer byte for byte.
  Installer with PC-side backup, plan, install, upgrade and uninstall; a full install on a freshly reflashed printer
  (14.11.2026). Updates from Fluidd; from 1.5.4 on they can add new modules too (the screen program still needs the PC).
- **Open tests:** a new module added by the update from Fluidd (no release with one yet). `load-temp-memory` with a real
  filament change (PLA after a hotter filament, two colours). `box-fan-threshold` and `box-fixes` are checked in code only
  (`box-heater-keepalive`: tested by the QIDI #34 reporter) - the author has no QIDI Box; reports from Box owners are welcome.
- **Later / ideas:** removing modules by the update from Fluidd, a restart of the touchscreen app from Fluidd, cutting and
  unloading without heating the nozzle (as in Valve-Oil for the Max 4 / Plus 5); more QIDI Box fixes when people report real
  problems; testers with other Q2 units welcome.
