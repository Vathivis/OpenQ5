# Stock startup and memory

The addresses below refer to the exact images identified in [startup.py](../startup.py). File offsets start at the application image. Flash addresses include the application base. RAM ranges use an exclusive end address.

## Reconstruct the initial RAM image

Run the following command with the local Q5 archive.

```powershell
uv run --python 3.15.3 startup.py C:\firmware\Q5.zip
```

The tool checks the image hashes and runs the stock scatter loaders in Unicorn. It stops before the next initialization handler. The resulting `build/startup/F103.ram` and `F407.ram` contain the initial static RAM bytes. The JSON reports give the written ranges, bounds and hashes. The tool fills unwritten bytes with `0xAA` to make gaps visible. The dumps contain data derived from the local firmware and stay in the ignored build directory.

Run the tests with the same archive.

```powershell
$env:Q5_ARCHIVE = 'C:\firmware\Q5.zip'
uv run --python 3.15.3 --with unicorn==2.1.4 --with pyelftools==0.32 -m unittest startup_test
Remove-Item Env:Q5_ARCHIVE
```

These are startup values before later initialization, constructors and application code. A value in the dump does not establish its value during printing. The emulator does not run the bootloader or initialize peripherals.

## Verified boundaries

| Item | F103 | F407 |
| --- | --- | --- |
| Application base | `0x08007000` | `0x08008000` |
| Stock file length | `0x73412` | `0x55AA8` |
| Reset handler offset | `0x730E0` | `0x556B8` |
| Scatter loader offset | `0x72EF0` | `0x554B8` |
| Stop before next handler | `0x72F90` | `0x5557C` |
| Initialized data range | `0x20000000..0x200028B8` | `0x20000000..0x20000D4C` |
| Zeroed BSS range | `0x200028B8..0x2000CE8C` | `0x20000D4C..0x2000CFF4` |
| Initial stack pointer | `0x2000F690` | `0x2000FFF8` |
| BSS end to initial SP | `0x2804` | `0x3004` |

The initialized range includes alignment bytes that the loader may leave unwritten. The F103 loader uses the zero handler at `0x223AA` and the compressed-data handler at `0x724E6`. The latter reads compressed bytes from file offset `0x731FC`. The F103 reset handler calls SystemInit at `0x72BBC` and enters the runtime at `0x73118`. The runtime calls main at `0x22876`. The F407 runtime calls main at `0x257E4`.

The distance from BSS to the initial stack pointer includes stack and possible heap space. Measure peak stack usage and check allocation paths before reserving any part of it for a patch. A startup dump cannot establish the available runtime margin.

## Flash and storage

The F103 GRID10 and TEST9 builds use the tail from file offset `0x73418` to an exclusive limit of `0x73800`. The original file ends at `0x73412`. These builds stay in the last occupied 2 KiB page under the page layout used by the build. The exclusive address limit is `0x0807A800`.

The [community experiment](COMMUNITY.md) uses the GRID10 file length as its limit. The current build occupies 472,992 bytes and ends at `0x0807A7A0` (exclusive), 96 bytes before the page boundary. The startup tables and compressed data stay intact. [audit.py](../audit.py) checks the addresses independently of the linker and compares the static RAM result with stock. The page calculation assumes the high-density STM32F103VE. See the [ST datasheet](https://www.st.com/resource/en/datasheet/stm32f103ve.pdf) and [ST RM0008, section 3.2](https://www.st.com/resource/en/reference_manual/rm0008-stm32f101-stm32f102-stm32f103-stm32f105-and-stm32f107-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=54). The application image alone does not establish the installed bootloader's erase or size limits.

The F407 builder limits its extension to offsets below `0x58000`, or absolute address `0x08060000`. The actual erase behavior depends on the board and bootloader. The F103 page assumption does not apply to F407 sectors.

The F103 NV routines at `0xF480` and `0xF8C4` access a RAM mirror at `0x20009A28`. [eeprom.py](../eeprom.py) follows their software I²C traffic through the stock byte routines at `0xFCD0` and `0xFD88`. Startup reads eight banks of 256 bytes. The simulated EEPROM returns the requested bytes and retains the bank during the repeated start. Only a hardware trace can confirm the actual chip and bus timing.

| EEPROM range (exclusive end) | Observed use |
| --- | --- |
| `[0,0x44C)` | Stock settings checksum range. The checksum byte at `0x68` is skipped. |
| `[0x4E0,0x540)` | 96-byte community map. Each complete save makes 50 two-byte writes with readback. |
| `[0x546,0x5AA)` | Stock 25 signed 32-bit heights. |

[nv_layout.py](../nv_layout.py) records the address and transfer size of known settings calls in `build/community/settings.json`. The boot reads include the community slot. Arbitrary settings writes such as `M206` can also address it. Unobserved code and computed addresses prevent a general claim that unused bytes are available for more samples.

The F103 literal `0x40022000` occurs at `0x72CA0` and is used by SystemInit for flash interface setup. A search for this literal alone cannot rule out other flash-controller access through computed addresses. Keep the vendor bootloader and unmodified firmware available for recovery.
