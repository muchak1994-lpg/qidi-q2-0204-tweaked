# Automm3: measuring maximum flow and pressure advance

Po polsku: [AUTOMM3.pl.md](AUTOMM3.pl.md)

## What you get

The printer measures, with the load cell in the toolhead and for **one particular filament**:

- the **maximum volumetric flow** (mm³/s) – how fast the hotend can melt this filament,
- **pressure advance (PA)** at several flow rates – sharper corners, less bulging when slowing down.

The measurement changes nothing on the printer. It gives you numbers to type into the filament profile in OrcaSlicer.

The measuring code is by Buddman69 ([Automm3AdaptivePA](https://github.com/Buddman69/Automm3AdaptivePA), own use only). The installer downloads it from the author's GitHub. The author has no Q2 and calls this build untested. We ran the measurement once, on a Q2 with firmware 02.04 (SUNLU PETG, 255 °C: 13.5 mm³/s, PA 0.040–0.062). We have not tried the question windows described below.

## When to run it

- a new filament (another brand or material),
- a nozzle temperature other than the one measured before,
- after a nozzle or hotend change.

It is not needed before every print. The module's settings are made for a **0.4 mm** nozzle.

## Installing

The module comes with the normal install and changes nothing by itself; the measurement is a command that you start. The PC needs internet access.

## Before you start

1. The printer is idle.
2. **The bed is empty** – the printer homes and lowers the bed.
3. The filament you are measuring is loaded into the toolhead.
4. You stay at the printer for the whole run (about 12 minutes).

## The measurement

In the Fluidd console type:

```
QIDI_CALIBRATE_BED
```

Question windows appear: nozzle temperature, nozzle diameter, layer height and line width, number of blocks, number of flow points, load cell scale. **Set the temperature of your filament**; the rest can stay. Nothing heats or moves until you press **START**.

To see only the plan first: `QIDI_CALIBRATE_BED DRY=1`.

The same as one command, without windows:

```
QIDI_AUTO_CALIBRATE_BED TEMP=245
```

Always give `TEMP=`. Without it the command uses **275 °C**, far too hot for PLA or PETG.

### What happens

1. Homing, a move to the purge chute, the bed goes down to Z200.
2. The nozzle heats.
3. The search for the maximum flow, over the middle of the bed.
4. The pressure advance measurement.
5. Heater off, nozzle wipe.

**A tangle of filament ("spaghetti") falls on the bed. That is normal.** Pick it up afterwards. The bed stays low; the next print homes Z itself.

If something goes wrong (for example filament wrapping around the toolhead), switch the printer off with its power switch.

## Results

At the end the console shows a block to copy:

- `max mm3` – maximum volumetric flow,
- `PA Centre Value` – a single PA value,
- `Adaptive PA Values` – rows of: PA, flow, acceleration.

Copy it right away. It is also saved in `/home/qidi/printer_data/qidi_pa/auto_cal_bed.json`.

## Entering them in OrcaSlicer

In the filament settings (not process, not printer):

| Field | What to enter |
|---|---|
| Section "Flow ratio and Pressure Advance" → **Enable pressure advance** | tick |
| **Pressure advance** | `PA Centre Value` |
| **Enable adaptive pressure advance (beta)** | tick |
| **Adaptive pressure advance measurements (beta)** | all rows of `Adaptive PA Values`, replacing what was there |
| Section "Volumetric speed limitation" → **Max volumetric speed** | a bit less than `max mm3`, for margin (e.g. 12 when 13.5 was measured) |

Save the profile under a new name, e.g. "SUNLU PETG Automm3". The old one stays as a way back. Slice the model again after the change.

## If it does not work

- **Unknown command** – the module is not installed, or Klipper was not restarted.
- **The run stopped with a message** – the later stages will not run. Read the message in the console; check that the filament feeds freely and the nozzle is not clogged.
- **Odd numbers** – do not enter them. Measure again with dry filament.
