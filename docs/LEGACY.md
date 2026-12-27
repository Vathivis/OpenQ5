# Stock F103 5×5 correction

[legacy.py](../legacy.py) reconstructs the stock F103 correction function in Python. Use `correction(values, x, y, z)` for a signed correction in motor steps. Supply 25 signed heights in row order, starting at the lowest X and Y. Coordinates, heights, grid spacing and fade limits are all in steps.

Run the comparison from the repository root with the folder that contains the matching `Q5.zip`.

```powershell
uv run --python 3.15.3 legacy.py C:\firmware
```

The test checks the stock F103 hash and calls its unmodified Thumb function at file offset `0x1a534` in Unicorn. The model runs independently of the emulator. No patched build or printer connection is required.

## What happens at the edge

The stock function clamps each **cell index** to 0 through 3. It keeps the full distance from the cell origin. A position outside the measured square therefore extends the slope of the last cell. The [GRID9 lookup](RESEARCH.md) holds the value at the boundary.

For example, the test uses a synthetic row with 9 steps at X = 42.5 mm and 26 steps at X = 85 mm. The row is at Y = 0. At X = 95 mm the stock function adds 4 more steps and returns 30 steps. At 80 steps/mm this is a further 0.05 mm of commanded correction. A different surface changes the magnitude and direction. This example does not measure a physical nozzle gap.

## Function inputs and operations

At entry R0 points to the motion state. R1, R2 and R3 contain X, Y and Z. The test sets R0 to `0x20001f18`. The table shows physical file offsets for the stock instructions.

| Offset | Operation |
| --- | --- |
| 0x1a53c | Return zero if the enable byte at R0 + 0x28 is zero, Z exceeds the limit at R0 + 0x24, or bit 6 at RAM 0x20002024 is set. |
| 0x1a55a | Read the mode at RAM 0x2000a44c. For mode 3, add the offset at R0 + 0x0c to both axes and use the pitch at R0 + 0x08. |
| 0x1a590 | Other modes use separate pitch and origin pairs at R0 + 0x10 and R0 + 0x18. |
| 0x1a5bc | Saturate both cell indices to two unsigned bits. Compute the lower sample index as X index + 5 × Y index. |
| 0x1a5d2 and 0x1a61a | Read four signed 32-bit samples from the EEPROM mirror at RAM 0x20009a28 + 0x546. Interpolate each row in X, then interpolate those results in Y. Each signed division truncates toward zero. |
| 0x1a664 | Keep full correction through the fade start at R0 + 0x20, and for Z below one step. Otherwise multiply by the remaining distance and divide by the fade range in single precision. Convert the result to an integer toward zero. |

## Test coverage and limits

All 3,736 comparisons matched. The reference setup uses mode 3, 3,400 steps between nodes and an origin of −6,800 steps on both axes. These correspond to 42.5 mm spacing and a square from −85 to +85 mm. The test fades from 80 to 800 steps. These settings describe the fixture. They are not a dump of a printer's EEPROM.

The tests include all nodes, one-step offsets, cell interiors, both signs of correction, positions beyond the square, fade boundaries, disable controls and a second mode with unequal axis spacing. Some test coordinates are outside the circular bed. They exercise arithmetic only. The Python model assumes positive pitches and ordinary calibration values that fit the signed 32-bit operations. It does not model overflow, the motion queue, cached corrections, calibration or the F407 image.
