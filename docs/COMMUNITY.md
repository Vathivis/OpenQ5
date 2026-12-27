# Q5 2.8 CFG for Robin Nano V1.2 F103

The patch changes the G33 survey, map storage, probe search and fatal error response. It keeps the original motion planner, timer handlers, heater control loop, switch reader, correction switch and fade. The F407 uses different function addresses and a different calling convention. This build accepts only the stock F103 image with the hash in [mesh_build.py](../mesh_build.py).

**Use this build for offline tests only.** Read the [verification report](VERIFICATION.md) for the checks that still require hardware.

## Set the probe pattern

Edit [Q5.CFG](../Q5.CFG) as plain ASCII text. Use LF or CRLF line endings. The maximum file size is 64 bytes. Use lowercase names, one setting per line, with no spaces, comments, blank lines or byte order mark. The last line can end without a newline.

| Setting | Accepted values | Effect |
| --- | --- | --- |
| `grid` | 5, 6, 7, 8, 9 or 10 | Required. Sets the number of logical rows and columns. Each node gets one physical probe call. |
| `rim` | 89 | Optional. Puts the second outer ring at 89 mm. The outer ring stays at 95 mm. Omit the line to use uniform radial spacing. |

The file goes in the SD card root as `Q5.CFG`. Keep the stock factory settings file separate. A file change alone cannot move the printer or change a stored map. The patch reads the file at three points.

- `M115 S1` reports the firmware ID and checks the file. It does not start a survey, move the printer or save a map. Ordinary `M115` does not access the file.
- The touchscreen checks the machine settings and the file when the operator confirms automatic leveling. It refuses to start with a disabled probe, an unsupported setup, a bad file or a required read error. The serial port reports the error.
- A new `G33` survey checks the file again. Keep the card and file unchanged during leveling. If the second check fails, earlier commands such as `G28`, `G333`, `M500` and `G32` can already have moved the printer or changed the settings.

The firmware does not import this file at boot. Map listing, edits, reset and normal Z correction do not read it.

The original automatic leveling sequence in the matching archive starts with `M104 S0`. That command sets the hot end target to zero. A standalone `G33` and the full menu sequence have different effects. A printer with a different saved menu sequence can also behave differently.

| Grid | Probe calls | Center point | Outer ring points |
| ---: | ---: | :---: | ---: |
| 5 | 25 | Yes | 16 |
| 6 | 36 | No | 20 |
| 7 | 49 | Yes | 24 |
| 8 | 64 | No | 28 |
| 9 | 81 | Yes | 32 |
| 10 | 100 | No | 36 |

The sample uses `grid=9` and `rim=89`. That gives a center point and four rings near 29.67, 59.33, 89 and 95 mm. The rings have 8, 16, 24 and 32 positions. One position is at X −89, Y 0. For a test location at X −89.6, Y −0.4, the nearest sample is 0.72 mm away. The uniform 10×10 pattern puts its nearest sample 11.18 mm away. A denser edge increases the spacing in the interior. This changes probe coverage. It cannot establish the cause of an adhesion problem or the physical nozzle gap.

To reproduce the circular GRID10 positions, use just `grid=10`. The 9×9 option here measures 81 circular positions. The older GRID9 square has 77 measured and four calculated positions.

## Test a change on the PC

Run the following commands at the repository root. Supply the folder with the matching archive.

```powershell
uv run --python 3.15.3 community.py C:\firmware
uv run --python 3.15.3 community.py --preview --config Q5.CFG
```

The build first reproduces the original F103 GRID9 and GRID10 patch hashes. It then compiles the new firmware and checks the output. The preview command requires a matching checked candidate. It reads your config through the candidate's ARM parser and the simulated FAT32 card. It checks every movement against independent coordinates. The card and printer are never opened.

| Local result | Contents |
| --- | --- |
| `build/F103-community.candidate` | Experimental application image without an update filename |
| `build/community/verified.json` | Tested image hash, input hash, symbols, patch locations and size limits |
| `build/community/preview.json` | Config hash, selected pattern, number of probes and simulated sector reads |
| `build/community/probes.svg` | Plan view of the simulated survey, with coordinates in the point titles |
| `build/community/probes.csv` | Exact order, X, Y and radius in mm |

A failed preview does not replace the previous plot. Check command success and the config hash in `preview.json` before using it. The example build is 472,992 bytes. Its SHA-256 is `f644340cdb52a9a5195d9d9d859ae58f097d77131fb51a7e9b456aa096b81a4c`.

## Probe travel and errors

The original code requests twice the configured Z range when it searches for the switch. With the archive settings that is 420 mm. The new code checks the approach at all nine downward search sites. It sets the lowest target to the configured probe height in whole steps minus 164 steps. It refuses a nonpositive stroke or one above 600 steps. At 80 steps/mm, a search from Z 23 mm with an 18 mm probe stops by Z 15.95 mm. The limit applies only to the search stroke. It cannot guarantee that the probe can compress that far or that the machine has a correct Z reference.

A failure of G32 or G33 detaches the remaining menu text before the next command can be issued. The original G30 handler clears the menu text on failure. A command that has already run or entered another queue can still have an effect. Check the settings and correction state after any failure. A new measurement can differ by one step from the original integer calculation, even with the same switch transition. See [the comparison](VERIFICATION.md#probe-and-motor-tests).

On a fatal error, the patch skips the stock recovery move, requests motor shutdown and sets both heater targets to zero. A disabled motor can no longer hold position. The stock heater service and PWM timer still have to run. The normal command queue retains the error until an explicit reset. The stock `M999 S` test also uses this handler. Do not use it to clear a fault. See [the fault tests](VERIFICATION.md#fault-handling-and-heater-outputs) for the differences between the stock and community versions.

## Read the serial report

| Report | Meaning |
| --- | --- |
| `Q5 rim=89 grid=9` | The next survey uses 81 positions and the two outer rings at 89 and 95 mm. |
| `Q5 grid=10` | The next survey uses the uniform GRID10 pattern. |
| `Q5: Q5.CFG absent` or `Q5: SD drive unavailable` | The next line gives the fallback layout. Check for these messages even if the grid number looks correct. |
| `Q5: Q5.CFG error` | The firmware could not read or parse the file. This request stops. |
| `Q5 setup error` | The survey failed a machine, position or storage check. A successful file query alone cannot clear this error. |

## Startup, survey and storage

1. The stock wrapper at file offset `0x1973e` loads its context pointer. The branch at `0x19742` enters the patch. It checks the EEPROM slot, delta mode, 80 steps/mm on all three axes, zero XY probe offsets, delta queue selection, probe height and the G333 state. The planned Z must be at least the probe height plus 5 mm, converted to whole steps. With the archive settings this is 1,840 steps or 23 mm. This check cannot prove the machine has homed or that the probe is clear.
2. [config.h](../config.h) opens `1:/Q5.CFG` for read access. It requests up to 65 bytes to detect excess data. It closes the file before parsing it. The original file API can mount a registered drive on the first open. See [SD tests](SD.md).
3. A missing file or unregistered drive selects the last valid circular layout. If there is none, the default is uniform 10×10. The firmware reports the fallback and selected grid over the serial output. A malformed file, duplicate key, unsupported value, or failed required read stops the G33 survey before probe movement. Other commands in a larger leveling procedure can have already moved the machine.
4. The layout stays in the caller's stack frame for the entire survey. The survey stores 25 to 100 signed heights in a separate buffer. A probe failure or rejected delta move leaves the prior EEPROM map in place. Check correction status again after a failure. The stock loop disables correction on entry.
5. The writer uses the existing 96 bytes at EEPROM offsets `0x4e0..0x53f`. It checks the RAM mirror, marks the save incomplete, verifies writes, and commits last. The format uses the [GRID10 scale and seven-bit samples](GRID10.md). Unused payload bits are zero. The last word is `0x1030 + grid` for uniform spacing or `0x1040 + grid` with the 89 mm ring. The integrity check includes the scale and layout. The stock 5×5 table at `0x546` remains intact.
6. Listing, manual edits and interpolation use the saved layout. Reset clears the correction values with the previous circular layout or the uniform 10×10 default. At the outer edge the correction follows the last ring on the same ray. The 89 mm option distributes the inner rings uniformly up to 89 mm. The last 6 mm form one interval. Coordinates round toward the center in 1/80 mm steps. The inverse mapping allows for two steps of radial rounding at the outer boundary.

## Compatibility and recovery

- Before a new survey, a blank slot uses the stock table. Valid GRID9 and GRID10 records remain readable. A successful save replaces the old dense record.
- Uniform 10×10 retains the GRID10 format. Earlier GRID10 code rejects other circular layouts. GRID9 ignores all circular records. The old firmware can run a new survey after a completed save. Do not expect a prior dense calibration to reappear on downgrade.
- Power loss during a save can invalidate the map. A new complete survey is required. A failed integrity check can require separate diagnosis. Never overwrite an unknown occupied EEPROM area to force a calibration.
- Keep the matching original image, current working build, printer settings and a copy of the calibration report independently. Restoring the original application does not restore prior EEPROM settings. Recheck leveling and Z offset after a change of firmware.

## Evidence still needed before use

The candidate ends at exclusive offset `0x737a0`, the same as the earlier GRID10 build. The last byte is on the same page as the last byte of the stock file. Confirm that the installed bootloader accepts this image and that recovery is possible. Check stack margin with interrupts and the real file driver. Verify drive registration, SD access and the serial grid report before relying on any pattern. Check the removable probe, clearance at all angles and the actual movement limits. The emulator cannot establish physical clearance.

The expected serial identity is `FIRMWARE_NAME:Robin Q5-2.8-CFG-F103`. The About screen shows 2.8. A future supervised test must check the survey results with `G33 L0`, correction status with `M323`, persistence after a restart and a repeat first-layer print under the same conditions.
