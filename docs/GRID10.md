# FLSUN Q5 2.6 GRID10

This experimental image targets the Robin Nano V1.2 F103 that uses `Robin_nano.bin`. It keeps the 2.6 display label and identifies itself over USB as `FIRMWARE_NAME:Robin Q5-2.6-GRID10-F103`. The F407 and the separate TEST9 motion and screen experiment are outside this build.

## Hardware checks

The archived USB log from 25 December 2026 reports the GRID10 F103 identity, enabled Z correction and 100 distinct map readings. The [first-layer replay](VERIFICATION.md#archived-first-layer) uses those measurements. This log covers the earlier GRID10 version. It supplies no hardware results for 2.8 CFG.

1. Check the build ID with `M115`. The About screen alone cannot distinguish the two 2.6 versions.
2. Before probing, check that the removable probe fits, that the bed is clear and that no clips or other objects obstruct the probe near the rim. Use the same bed temperature and heat soak as the comparison print.
3. Run automatic leveling with the probe attached. Watch the first survey and stop it if the probe could miss the glass or strike an obstruction. The farthest positions use the GRID9 radius at different angles. Clearance at those angles still needs a physical test.
4. Remove the probe before Move Z0. Check the Z offset using the normal Q5 procedure. After a restart, check `M323` for enabled correction and `G33 L0` for 100 distinct readings. Only then repeat the same five-line test.

A valid prior GRID9 calibration stays readable until a successful survey. A failed probe or rejected move leaves that map intact. No physical movement, switch timing, bootloader behavior, stack margin under interrupts or adhesion has been validated by the host tests.

## How 100 points fit on the bed

Each logical coordinate is an odd integer from −9 through +9. Each square ring is projected onto a circle of radius `95 × max(abs(i), abs(j)) / 9` mm. Each coordinate is rounded toward the center in 1/80 mm steps. The survey visits ten curved rows of ten points. All 100 heights come from physical probe calls, with 36 positions just inside the 95 mm radius.

On the left, the two positions at X −94.4125 and Y ±10.4875 extend the former X −76 limit. The next pair is at X −90.1125 and Y ±30.0375. The center is between four samples. The inverse mapping uses the distance from the center and the larger absolute coordinate. Bilinear interpolation uses four values with 128 subdivisions per logical cell. Beyond the survey circle, the correction follows the nearest radius on the same ray. The original enable switch, cache and fade remain in use.

## Storage and rollback

The same 96 bytes at EEPROM offsets 0x4e0 through 0x53f hold the state, check value, 100 packed seven-bit samples, scale and format tag. The original 5×5 data stays at 0x546. The scale is one step for peak absolute readings through 63 steps (0.7875 mm), two through 126, and three through 160. Scales two and three round by at most one step (0.0125 mm). The survey rejects larger readings. Manual point edits require an active GRID10 record and select the nearest logical node.

The writer checks the EEPROM mirror, sets a temporary 0xa10a state, verifies each word and commits last. The final state is 0x9159 with tag 0x103a and a valid check value. GRID9 treats that state as an incomplete save, ignores the GRID10 samples and allows a new GRID9 calibration. After a successful GRID10 save, rollback to GRID9 requires a new leveling cycle. If power fails during a GRID10 save, complete a new GRID10 survey before rolling back.

## Offline validation

`grid10.py` verifies the baseline hash, patch boundaries, identities, simulated survey coordinates, saved data, failed moves, interrupted writes, downgrade, interpolation, map controls, left-edge response and motion replay. The motion test compares matching surfaces in both arithmetic modes. An additional synthetic depression must move all three towers by the same height correction without changing Cartesian commands.

The GRID10 F103 file ends within the same 2 KiB flash page as the original image. Its tested size is 472,992 bytes. SHA-256 is `18668bfa882658acdbe141eb7e58f48bc131cf20350e2ed31c216ae1ede8d674`.

The benchmark runs the F103 code in Unicorn at 377 positions on a uniform +0.05 mm surface. The table shows median instruction counts. Actual clock cycles, serial throughput and print time require hardware measurements.

| Operation | GRID9 | GRID10 |
| --- | ---: | ---: |
| Fresh correction at Z 0.35 mm | 498 | 448 |
| Correction at Z 11 mm, after fade | 10 | 10 |
| Double precision tower calculation with fresh correction | 3321 | 3271 |
| Single precision tower calculation with fresh correction | 1980 | 1929 |
| Single precision with cached correction | 1477 | 1477 |

Both versions check all 46 payload words on each fresh lookup. GRID10 groups loop iterations to reduce the branch count. Interpolation only reads four samples. A much larger map would require more persistent storage and a different validation strategy.
