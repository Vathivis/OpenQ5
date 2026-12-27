# Reconstruct and patch a Q5 function

Keep the original archive outside Git. Run all commands at the repository root. Supply the directory with your own matching `Q5.zip`. The two inputs have separate hashes, flash addresses, ARM cores and floating-point conventions. A version number cannot identify an image.

## Locate the behavior

```powershell
uv run --python 3.15.3 atlas.py C:\firmware --find G33
uv run --python 3.15.3 atlas.py C:\firmware --board F103 --find file_open
uv run --python 3.15.3 atlas_test.py C:\firmware
uv run --python 3.15.3 startup.py C:\firmware
uv run --python 3.15.3 legacy.py C:\firmware
```

[The index](ATLAS.md) records candidate function starts, direct calls, branch tables, literal loads and unresolved edges. The tests execute the stock command selectors before the case bodies. [Startup reconstruction](MEMORY.md) runs only the static data initialization. The [legacy lookup model](LEGACY.md) is a separate implementation checked against stock ARM results. These steps do not need Ghidra.

## Generate a local C listing

Use [Ghidra 12.0.4](https://github.com/NationalSecurityAgency/ghidra/releases/tag/Ghidra_12.0.4_build) with a JDK. The tested host used Windows x64, Java 21 and Python 3.13. Supply the extracted Ghidra directory that contains `support/analyzeHeadless.bat`. Omit `--board` to process both images.

```powershell
uv run --python 3.15.3 decompile.py C:\firmware C:\tools\ghidra_12.0.4_PUBLIC --board F103
```

[decompile.py](../decompile.py) checks the selected stock image, regenerates the index and reconstructs initial RAM. Every run creates a separate local project under `build/ghidra/`. It leaves earlier project edits intact. [Q5Seed.java](../ghidra/Q5Seed.java) loads the initial RAM, marks the unresolved F103 prefix as data, and separates command case labels from function entries. [Q5Export.java](../ghidra/Q5Export.java) exports one listing with an index. The driver checks that each row points to the correct address and line.

| File in the printed directory | Use |
| --- | --- |
| `F103.gpr` or `F407.gpr` | Open with Ghidra for instruction-level inspection. Keep the adjacent project directory with it. |
| `firmware.c` | Search decompiled functions. The comments identify the flash addresses. |
| `functions.tsv` | Look up file offsets, flash addresses, names, one-based line numbers and export status. |
| `seeds.tsv` | Compare the input labels and candidate functions with the final index. |
| `ram.tsv` | Check the observed addresses, labels and data types from [ram_fields.py](../ram_fields.py). |
| `summary.json` | Check the stock hash, counts, unmatched labels and missing candidate entries. |
| `memory.json`, `static.ram` | Check initialized ranges. Unwritten alignment gaps use the test fill value. |
| `headless.log` | Inspect warnings, analysis results and script failures. |

The first local 12.0.4 analysis produced 924 F103 function listings and 1,571 F407 listings. Ghidra matched the initial 910 F103 and 1,553 F407 candidate starts. It found 14 and 18 additional starts respectively. See the [index comparison](ATLAS.md#scope-and-evidence) for later changes and the [tracker](../README.md#reconstruction-progress) for the current names and verified rewrites.

An earlier run with named functions first missed 23 requested F103 starts and 42 F407 starts. [decompile.py](../decompile.py) now visits likely tail call targets before the caller. For example, the F103 branch at `0x19348` leads to a separate register save at `0x19958`. The new export keeps all prior starts. This order gives a separate listing for each candidate. It cannot prove the true function boundaries. A tool can mistake data for code, split a routine or miss an indirect call. Review the instructions and callers before using a recovered type, argument or control path.

The listings are pseudocode. They cannot rebuild the complete stock application. The F103 range `[0x130,0x8000)` stays opaque. The updater is outside the application. Core hardware drivers, interrupt behavior, touchscreen workflows and much of the application still need manual verification. Keep projects, dumps, logs, images and listings local.

## Example patch path

The G33 dispatch has separate branches for listing, reset, point edits and survey. Only the survey branch of G33 reads the card. The menu and M115 S1 can also check the file. All offsets in this table are physical F103 file offsets.

| Offset | Intervention | Verification |
| --- | --- | --- |
| `0x11b66`, `0x11c9c` | Keep the fatal error until a reset command. Preserve the rest of the G30 and G32/G33 cleanup. | Check both queue paths before and after the reset. |
| `0x11c94`, `0x11ca0` | Handle a setup error separately from a probe fault. Cancel the rest of the leveling menu on G32 or G33 failure. | Run the menu service again after a failure. Check the command cursor and settings writes. |
| `0x139c8` | Add the M115 S1 file check. | Plain M115 still gives the firmware name without a file read. |
| `0x19742` | Branch from the original wrapper to the configuration check. Preserve R0 and stack alignment. | Invalid settings return before probe start. |
| `0x198fa`, `0x19900` | Redirect reset and reuse the rest of the old reset routine for the shared probe checks. | Reset the map and check that the saved layout remains valid. |
| `0x19cd8` | Reserve 36 bytes for stock locals and 200 bytes for samples. The wrapper keeps the selected layout above the saved registers. | The emulator checks SP and saved registers at each return. |
| `0x19df6` | Use the selected row width and the signed coordinate transform. Resume the stock movement code at `0x19e7a`. | Compare the order and bounds of every target with an independent calculation. |
| `0x19ff0` | Capture the returned height. Check limits before saving. | Simulate movement and probe errors, interrupted saves, reload and rollback. |
| `0x1a55a` | Select the correct lookup for the saved format. | Compare nodes, interpolated heights and queued motor steps. |
| `0x1a7f0` | Reuse the old listing loop for map readers, listing and manual edits. | Read original and dense records. Compare heights before and after each edit. |
| `0x25b8c` | Check the probe settings and file at menu confirmation. | Reject an invalid setup or bad first read before any automatic command. Also test a later read failure. |
| `0x29b58`, `0x29b84` | Skip the move from old coordinates. Call the full stop routine. | Check commanded position, both targets, the control loop and timer output writes. |
| `0x31c28` to `0x341ea` | Replace seven repeated search setup blocks and two other calls. See the exact intervals in [patches.py](../patches.py). | Check the nine sites, the timer pulses and the travel limit with and without a switch signal. |
| `0x73418` | Link the coordinate calculation after stock initialization data. | Check padding, the exclusive end at or below `0x737a0` and the input hash. |

## Add another setting

1. Write down when the firmware needs the setting and what must happen for a missing or invalid value. Keep the parse and validation logic in [config.h](../config.h). Add parser and SD tests before attaching it to a hook.
2. Decide whether the result has to survive a restart. Any setting that changes the interpretation of saved heights needs an unambiguous record identifier. Keep saved data independent of later card changes. Check migration from the old tags and rejection by older readers.
3. Keep the coordinate calculation and its inverse in [community.h](../community.h). Verify each point with an independent reference. The current frame and seven-bit storage limit the grid to 100 samples.
4. For a new call site, identify argument registers, displaced instructions, other incoming branches, literals, alignment and the return address. Add a named Thumb adapter in [hooks.S](../hooks.S). Give each replacement a specific slot and a size limit in the layout. Use the actual target ABI. A slot in F103 conveys no information about F407.
5. [mesh_build.py](../mesh_build.py) retains an old F103 reference convention. For physical offsets at or above `0x19000`, convert to reference offsets by subtracting the negative delta once. The linker converts back. Use physical offsets in the index, documentation, flash checks and Ghidra. New entries in `FILE_API` currently precede this threshold.
6. Run `uv run --python 3.15.3 preflight.py C:\firmware`. Check the occupied ranges and exported symbols in `build/community/verified.json`. This run also checks the previous patch hashes. See [the verification report](VERIFICATION.md) for the optional independent emulator, print replay and remaining hardware tests.

Do not run simultaneous builds from the same directory. The historical builders share object files and a linker script. Keep the source and tests in Git. Review source provenance and choose distribution terms before a public release.
