# Q5 firmware research notes

## Scope and evidence

The starting point is the Q5.zip package used for the 2.5 build. The SHA-256 of that local archive is `1d29f5557face72bddf4171a78cc4a542fc5a557755382397054430ffbe1819e`. The two inner image hashes in [mesh_build.py](../mesh_build.py) identify the exact supported inputs. A package label by itself is insufficient to identify a board or image.

The project recovers selected behavior from the Thumb code. It uses literal references, call sites, branch destinations, RAM reads and emulator traces. Function names in this project describe observed behavior. The original source names and compiler options are unknown. Each new function has a C implementation or a short assembly adapter. The rest of the firmware comes from the user's local input.

## Address conventions

All addresses below are physical file offsets unless they start with `0x2000`, which indicates RAM. The F103 file maps at `0x08007000`. The F407 file maps at `0x08008000`. In the imported F103 builder and the emulator's integer call helper, reference offsets at or above `0x19000` have a historical adjustment of −0x7c. The new linker and the replay hooks use physical offsets directly. Do not apply that adjustment twice.

## 2.6 map

The F103 survey starts at 0x19cd4. The changes preserve the original motion and probe calls. At 80 steps/mm, a 19 mm interval is 1,520 steps. The survey goes left to right from Y +76 to −76. It measures 77 positions within a radius of 95 mm. The remaining four corners are calculated from neighboring rows and columns. The outermost correction is held beyond each edge of the square. A probe cannot detect a small feature between samples.

The EEPROM range 0x4e0 through 0x53f contains a marker, a 16-bit check value, 81 low bytes and 11 sign bytes. The F103 RAM mirror starts at 0x20009f08. The legacy 5×5 table starts at EEPROM offset 0x546. Blank storage allows legacy lookup. An incomplete save or failed integrity check suppresses the new correction. The firmware checks the configuration, probe offset and sample range. It verifies each word after writing. A power loss during a save can invalidate the map.

G33 listing, reset and manual edits use the new table after calibration. The underlying G32 operation and manual button layout are unchanged. The two-stage interpolation truncates each division toward zero. It retains the original enable and fade logic.

## 2.7 TEST9 motion

The F103 has three copies of the tower calculation. A flag at 0x20002024 selects the arithmetic path. We test both choices without assuming which is active on a given printer.

| Function or observation | File offsets |
| --- | --- |
| Z correction and cached lookup calls | 0x1a534, 0x1bcbe, 0x1e5ac, 0x1fa30 |
| Standalone three-tower conversion | 0x1e580 |
| Inlined conversion regions in the tests | 0x1bcd8 to 0x1c150 and 0x1fa4a to 0x1fed4 |
| Original single and double square roots | 0x3811c, 0x317c8 |
| 2.6 map check entry | 0x196d0 |

For each tower the code subtracts the squared X and Y distances from the squared rod length. Both paths retain the original coordinate checks, motion limits and queue writes. [optimize.py](../optimize.py) lists the nine call sites for each path.

- **Single precision.** The new root normalizes the mantissa, uses integer Newton iterations and checks the final half-step bounds. The original code handles special inputs, the addition of 0.5 and Z, and final rounding. The native test checks all 16,777,216 mantissa and exponent parity combinations. Separate ARM tests compare representative bit patterns to 2.5.
- **Double precision.** The inputs at the selected sites come from integer step differences and an integer Z offset. The fast path computes the integer square root, adds Z and accounts for truncation toward zero when the result is negative. Large inputs take the original arithmetic path. The helper is specific to these sites and is unsuitable as a general double square root.
- **Map lookup.** Eight consecutive words share one loop test. Each lookup still checks all 46 words in order. The map representation, signed precision, interpolation and fade thresholds stay the same.

The extension starts at 0x73418 and must end by 0x73800. This keeps it within the last 2 KiB interval already occupied by the input. The linker fails on an unexpected section, overlap, missing hook or size violation. The output is 472,848 bytes, with 240 bytes remaining in that interval. No clock changes are included.

## Progress on the original screen

The screen constructor at 0x54bda selects menu 0x1d. The automatic layout uses the button handle at 0x20002308. The original label pointer is at 0x2000ac3c. The text setter at 0x49ff4 copies the string via 0x59c50 and requests a redraw. The icon update at 0x5518e remains unchanged.

The wrapper displays 00/77 at entry. The hook at 0x19ffe stores each accepted height and increments the displayed count from its grid position. It skips extrapolated corners. The wrapper restores the language-specific label on return, including errors. Screen, layout, label, selection and window checks guard the update. The test substitutes the window and label calls and checks their arguments. It cannot verify paint timing, text fit, actual touchscreen state or how long 77/77 is visible.

## Evidence still needed

1. Check RAM and stack margins, the final flash layout and the actual board's update behavior before a hardware trial. Preserve the existing package and printer settings independently.
2. Check that the label refreshes between measurements, restores the original text and leaves the Move Z0 and Adjust Z prompts intact. Confirm that calibration still works after a restart.
3. Compare a physical first-layer print at the same temperatures and Z offset. The map describes a correction relative to calibration. It cannot establish the remaining nozzle gap.
4. Measure cycles and queue behavior on the target before making a print-speed claim. The emulator does not model real interrupt timing or motor behavior.

The F407 image remains at the reproduced 2.6 baseline. The new assembly sites, display addresses and numerical helpers are specific to the F103 image.
