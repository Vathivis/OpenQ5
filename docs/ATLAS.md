# Q5 stock firmware index

Use the index to trace a command to its handler and find other users of a function or constant. Use the same local `Q5.zip` as the [builder](../README.md). [atlas.py](../atlas.py) checks each selected image against its SHA-256 before analysis. It writes only local indexes in `build/atlas/`. It does not open a serial port or modify a firmware image.

## Find a patch site

```powershell
uv run --python 3.15.3 atlas.py C:\firmware
uv run --python 3.15.3 atlas.py C:\firmware --find G33
uv run --python 3.15.3 atlas.py C:\firmware --board F103 --find survey_entry
uv run --python 3.15.3 atlas.py C:\firmware --board F103 --find 0x147c4
uv run --python 3.15.3 atlas.py C:\firmware --board F103 --find remaining_probe_steps
uv run --python 3.15.3 atlas.py C:\firmware --board F103 --find 0x20002080
uv run --python 3.15.3 atlas_test.py C:\firmware
```

The first command writes `F103.json` and `F407.json`. Use `--board` to select one image. Each run reads the stock image again. Use `--offline` after `uv run` if Python and the packages are in the local cache.

Use a case such as `G33` to list reachable calls. Use a function name to see its callers and calls. An offset such as `0x147c4` finds exact call targets and literal references. Outgoing calls start at a block entry. The walk stops at a different case or function. Shared cleanup can appear in more than one case. A possible path can depend on the command arguments or the printer state.

All code locations below are physical file offsets. Add `0x08007000` on F103 or `0x08008000` on F407 to get the flash address. Do not apply the historical adjustment in [mesh_build.py](../mesh_build.py) to this index.

| Stock operation | F103 | F407 |
| --- | --- | --- |
| Command dispatch | 0x14a30 | 0x168d8 |
| G handler | 0x113cc | 0x14220 |
| M handler | 0x12acc | 0x15444 |
| G32 case | 0x11c18 | 0x14884 |
| G33 case | 0x11c42 | 0x148bc |
| G33 list call | 0x11c4c | 0x148ca |
| G33 reset call | 0x11c5c | 0x148e0 |
| G33 manual edit call | 0x11c7a | 0x14938 |
| G33 survey call | 0x11c8e | 0x14958 |
| Survey entry → survey loop function | 0x1973e → 0x19cd4 | 0x19a62 → 0x19f94 |
| Probe measurement call in survey | 0x19fa6 | 0x1a0f2 |
| M115 case → identity pointer slot | 0x139c0 → 0x147c4 | 0x15ece → 0x16980 |
| M323 case | 0x145c4 | 0x165f6 |
| Z correction | 0x1a534 | 0x1a190 |

For example, the F103 G33 case calls the wrapper at 0x1973e. Its instruction at 0x19742 branches to 0x19cd4. The wrapper supplies an argument before the branch. Verify the argument and the live registers when you select a hook. Check other incoming branches, the complete displaced instructions, and any literal pools. The index cannot prove that a region is available for new code.

## Scope and evidence

The table records the initial comparison with Ghidra 12.0.4. The [live tracker](../README.md#reconstruction-progress) counts new entries as we recover them. New entries can divide an existing block or expose additional instructions.

| Measurement | F103 | F407 |
| --- | ---: | ---: |
| Image bytes | 472,082 | 350,888 |
| Candidate function entries | 910 | 1,553 |
| Entries with a matching Ghidra start | 910 | 1,553 |
| Additional Ghidra starts | 14 | 18 |
| Named function entries | [Live tracker](../README.md#reconstruction-progress) | 22 |
| RAM labels | 73 | 4 |
| Basic blocks | 29,227 | 24,352 |
| Bounded branch tables | 32 | 13 |
| PC-relative word loads | 6,434 | 4,896 |
| Bytes decoded as instructions | 323,356 | 248,990 |
| Vector, literal and branch table bytes | 14,264 | 12,191 |
| Bytes excluded as opaque | 32,464 | 0 |
| Other unclassified bytes | 101,998 | 89,707 |

The F103 display tests confirmed five more starts. Ghidra had already separated the color conversion at `0x5f8f6`. The branch at `0x4f45a` follows a separate tail branch. The Thumb pointers at `0x72ec4` and `0x72ec8` refer to `0x58b68` and `0x58b6c`. The latter branches to a short mask function at `0x5f90c`. The original Ghidra list did not separate those four starts. Each has a direct test against the original instructions.

The F103 directory functions at `0xccf8` and `0xd18c` also occur in the initial Ghidra list. Both start after earlier returns. The directory creation code at `0xdf84` follows a table and ends at `0xe8de`. The first Ghidra list missed this entry. Tests call all three directly. No call from the main application has been identified for these entries.

The touch movement filter starts at `0x58144`. At `0x58168` it branches to the position handler at `0x5f51c` after restoring its stack. This handler updates the pressed flag and branches to `0x5ff24`. Neither the original index nor the first Ghidra list had separate starts for the filter and handler. The direct tests check the separate calls and the complete sequence.

The display formatting code adds two starts. The integer formatter restores its frame and branches from `0x5e3ee` to the decimal formatter at `0x5fc8e`. The branch at `0x5e406` selects the font height calculation at `0x5fd24`. Only the latter target was a separate start in the first Ghidra list. Tests enter both routines and their callers. A continuation inside a partly recovered function does not count as another start.

The fixed font table at `0x705d0` supplies draw, width, information and coverage methods. After the draw routine, three pointers identify separate starts at `0x7295e`, `0x72974` and `0x7297a`. Four proportional font tables at `0x691b4`, `0x6d53c`, `0x6ed4c` and `0x70bfc` supply the same three methods at `0x723c4`, `0x72418` and `0x7241e`. Direct tests call all six entries with synthetic descriptors.

The UTF-8 and single-byte tables at `0x395b8` and `0x4b094` each give four function pointers for reading, sizing and encoding a character. The table at `0x7310c` adds the line length entry between the known line width and draw routines. For formatted output, the instructions at `0x24ea2` through `0x24ea6` compute `0x2256f` relative to the application file. Clearing the Thumb bit gives the writer at `0x2256e`. Direct tests exercise this entry and check its updated write pointer.

The analyzer starts from exception vectors, project labels and plausible function entries. A direct call or an aligned Thumb pointer with an entry that saves the link register supplies additional candidates. The analyzer follows direct branches and calls. It resolves a register transfer immediately after a matching literal load. It follows a PC-relative branch table only when a nearby compare and unsigned branch give its size.

The F103 menu clear function has a conditional exit before it saves LR and aligns SP. Neither instruction changes R1. The table at `0x2db7c` selects 34 cases with 29 destinations. Six cases share the cleanup block. The recovered destinations add 176 instruction bytes and 34 table bytes to the index. The function count stays the same.

On F103, 27 call sites lead into the early archive area. For example, the M21 case calls 0x158. The index keeps the incoming references and excludes the opaque range [0x130, 0x8000) from analysis. The separately visible F103 routines include `volume_register`, `file_open`, `file_read`, `file_close` and `disk_status`.

The command drain at `0x10964` accounts for the two recording requests at `0x10990` and `0x10ac4`. Its tests stop at both calls. The [output and SPI tests](../reconstruction/extra_entries_test.py) enter `0x23454` and `0x23ca4` directly. We have no mapped caller for these three functions. The last of the twelve LCD methods at `0x72eec` points to a return at `0x5ecc0`.

The index now contains 922 of the original 924 F103 Ghidra starts. The two remaining labels at `0x4da86` and `0x7305c` are inside `string_compare_n` and `application_exit`. No direct call or Thumb pointer currently identifies either label as a separate entry.

The `ram` entries come from [ram_fields.py](../ram_fields.py). Query them by name or absolute RAM address. The result lists direct loads of that address. An access through a base register and a field offset can exist even if no instruction loads the exact address. The same names appear in the [local Ghidra export](PATCHING.md). Use `--find tim2_irq`, `--find step_delta_queue` and `--find delta_endstops` to follow the [probe stop](VERIFICATION.md#f103-code-locations).

For the [fault tests](VERIFICATION.md#fault-handling-and-heater-outputs), compare `current_mm` and `last_command_mm`. The update at `0x15d94` always writes the former. It writes the latter only if its argument is nonzero. The original `fatal_stop` checks the current Z, but `relative_move` uses the last command position. Follow `stop_machine`, `manage_heaters`, `tim4_irq` and `pwm_and_adc` to distinguish a target change from a port write.

The two dispatch chains each contain 25 G numbers and 80 M numbers. [atlas_test.py](../atlas_test.py) runs the original selectors in Unicorn with inputs 0 through 1000 and 65535 on each board. It compares all 4,008 destinations and stops before the case bodies. Several numbers share a return path. For example, M117 selects the same return as M3 on F103. A selector match alone does not establish support for a command.

These are static estimates. An indirect transfer can have unknown targets. A compiler can share a block between functions. Data can resemble an entry or an instruction. Unclassified areas can include code, strings, graphics and tables. The counts measure parts of the file, not execution coverage or the amount of recovered source. Use independent instruction checks and emulator tests before changing any site.

## JSON fields

Numbers are integers. Offsets start at zero, and each end offset is exclusive. `base`, `initial_sp` and loaded literal values retain their actual 32-bit values.

| Field | Meaning |
| --- | --- |
| `board`, `sha256`, `base`, `size` | Exact input identity and mapping |
| `vectors` | File offsets for vector slots 1 onward, starting with reset. Reserved slots are null. |
| `commands`, `defaults` | Case offsets by code and unmatched destinations by G or M |
| `functions` | Each candidate has an `entry`, optional `name`, `evidence`, block starts and `calls` as [site, destination, kind]. A branch into another function is a `tail_candidate`. |
| `fragments`, `fragment_blocks` | Independently entered sections of the SD settings parser with incoming register and stack requirements. The `exits` list gives the site and target of each transfer out of the mapped application. |
| `blocks` | Each block has `start`, `end`, final instruction `site` and `edges` as [kind, destination]. A null destination marks a return, unresolved transfer or trap. |
| `tables` | [instruction offset, TBB or TBH mnemonic, ordered target offsets] |
| `literals` | [load instruction offset, literal slot offset, loaded word]. The word can be a RAM address, flash address, peripheral address or number. |
| `coverage`, `ranges` | Byte counts and [start, end, classification] for the complete file |

`anchor` identifies a project label. `vector` and `call` identify vector and decoded call targets. `pointer_push` and `bl_push` indicate a candidate from the initial scan. `branch_push` marks a branch to a possible prologue. Names describe inferred behavior. Keep the generated research files local.

Use `--board F103 --find config_line_tail` for the SD parser. Its three fragments occupy 5,332 instruction bytes, reported separately from the function index. The branches to the early archive at the end of the screen option have seven sites. They are separate from the 27 direct calls listed above.

## F103 constructor tables

The C runtime at file offset `0x72ef0` walks records from `0x72f60` to `0x72f90`. The first word of each record specifies a Thumb target relative to the address of that word. The handler returns the address of the next record. The records clear RAM, initialize data and start the constructors.

The last handler at `0x72f90` supplies the word range `[0x730f0, 0x73100)` to `0x72fb0`. Use the same relative address rule for each word. The first two targets initialize timers at `0x2a694` and motion at `0x14c14`. The third target is outside the mapped application. The last target at `0x72e68` initializes both serial ports. At `0x72e88` and `0x72e9c` it calls the serial constructor at `0x2c9d8`. These calls confirm two entry points missing from the first index. The [startup tests](../reconstruction/startup_test.py) check the order up to the third transfer. The [serial tests](../reconstruction/transfer_serial.py) check the final target separately.

## Current F103 map

The current index has 962 named functions, 29,918 basic blocks, 33 bounded branch tables and 6,499 literal loads. The initial Ghidra comparison above remains a record of the first scan.

| F103 content | Bytes |
| --- | ---: |
| Vector words | 304 |
| Opaque range excluded from analysis | 32,464 |
| Indexed instructions | 330,150 |
| SD parser fragments | 5,332 |
| Literal pools | 12,764 |
| Branch tables | 1,366 |
| [Other application data and gaps](F103-data.csv) | 89,702 |
| Total | 472,082 |

The call at `0x73120` enters `application_start` and cannot return. Its next 44 bytes contain text and display callbacks before the first default interrupt handler. At `0x7265c`, a debugger can resume execution after the breakpoint. The branch at `0x7265e` returns to `0x72658`. The [index test](../atlas_test.py) checks both cases. The [runtime test](../reconstruction/scatter_test.py) resumes the debugger request twice and checks the third stop.

The F103 decoder receives zeroes in the excluded interval. The selector tests load only the application bytes from file offset `0x8000` onwards. The [caller list](F103-services.csv) separates checks of calls with supplied replies from the missing service implementations.
