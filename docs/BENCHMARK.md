# F103 instruction counts

The table gives the median number of ARM instruction callbacks per call. Parentheses show the minimum and maximum across 77 XY targets.
Negative percentages indicate fewer instructions than 2.6. These counts do not measure clock cycles or print time.

| Operation | 2.5 | 2.6 | 2.7 TEST9 | Change from 2.6 |
| --- | ---: | ---: | ---: | ---: |
| Lookup at 0.2 mm | 64 (64–64) | 498 (496–500) | 331 (329–333) | -33.5% |
| Lookup at 11 mm | 10 (10–10) | 10 (10–10) | 10 (10–10) | +0.0% |
| Double / cached | 2817 (2756–2835) | 2817 (2756–2835) | 1293 (1216–1313) | -54.1% |
| Double / lookup | 2886 (2825–2904) | 3320 (3259–3337) | 1630 (1552–1647) | -50.9% |
| Single / cached | 1476 (1437–1489) | 1476 (1437–1489) | 1125 (1085–1137) | -23.8% |
| Single / lookup | 1545 (1506–1558) | 1979 (1940–1991) | 1461 (1421–1473) | -26.2% |

## Method

The test runs the original Thumb code in Unicorn 2.1.4 with the Cortex-M3 model. It counts UC_HOOK_CODE events after clearing the translation cache. It resets the counter before each call. Test setup and output comparisons are outside the measured interval.

The lookup rows call the correction routine at file offset 0x1a534. The tower rows call the complete three-tower conversion at 0x1e580. Both modes use the same synthetic geometry, 80 steps/mm, a 214.1 mm rod, a 106.9 mm radius and towers at 210°, 330° and 90°. The first layer is at 16 steps. The cache is preset to reuse zero or to force a fresh lookup. All grids have a uniform +4 step correction. Version 2.5 uses 5×5 and both later versions use 9×9. A separate test checks nonuniform maps.

These are isolated calls. The actual mix depends on the mode, Z changes and cache reuse. The test excludes the planner, interrupts, display drawing, motors and physical probing. It cannot establish a higher maximum print speed.

## Image SHA-256

- 2.5    `a0c1e2858707c84b01eae83b5e3d8a78096fc50ae96ce39f51268cda07c162fc`
- 2.6    `46b5c7795231f36910e5fdd1bac1a5ede0064f4c08ffc5ee81f8f80ec5f76bbf`
- 2.7 TEST9    `0062edcb78cea92c79864a65b143bea23348ffeb9bae6976ded45bc25eb543b6`
