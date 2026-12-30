# Q5 F103 boot and recovery

**DIAG-01 and DIAG-02 Tools both booted on this Q5.** The [DIAG-02 Tools hardware report](F103-diagnostic.md#first-hardware-observations) confirms the upright screen, basic touch input and USB serial identification. Temperature accuracy, electrical output levels and physical rollback remain unverified.

## What applies to this printer

The owner read V1.2 on the board and confirmed it is the same controller that ran GRID9 and GRID10. On 25 December, the SD file after the first update was `ROBIN_NANO.CUR`. Its recorded SHA-256 matched the GRID9 application. A later update used `Robin_nano.bin` alone. The printer then reported [GRID10-F103 and 100 map readings](GRID10.md#hardware-checks). These two installations establish the SD route on this controller. Both were modifications of the original application.

The read-only card check on 29 December found FAT32, 4,096-byte allocation units and `ROBIN_NANO.CUR` in the root. It found no pending `.bin` update. It did not open the card's firmware. A name alone cannot identify the installed version or prove that the file is a usable backup.

On 30 December, the 38,956-byte DIAG-01 file written to the card matched the SD candidate below and the independent rebuild byte for byte. The owner reported that the update finished and the application was running. This supports the SD filename, packaging and entry address on this controller. There was no readback from the printer. The first boot provides no test of DIAG-02, the serial port, temperature accuracy or the touch and SD interfaces in the application.

| Question | Evidence and conclusion |
| --- | --- |
| Which build? | [FLSUN's Q5 configuration](https://github.com/Flsun3d/Flsun_Speeder_Pad/blob/bb4bb2dcf55ee68572bbdf0c14a005d1be01e9a8/firmware/Q5-klipper/printer.cfg#L1-L14) specifies STM32F103, a 28 KiB bootloader, USART3 and the MKS packaging step for `Robin_nano.bin`. It distinguishes the F407 build. |
| Which filename? | The Q5 F103 uses `Robin_nano.bin` at the card root. [Generic V1.2 instructions](https://github.com/makerbase-mks/Klipper-for-MKS-Boards/blob/main/MKS%20Robin%20Nano%20V1.x/generic-mks-robin-nano-v1.cfg#L1-L11) can specify `Robin_nano35.bin`. Use the printer-specific evidence. Do not mix the files or infer the processor from a name alone. |
| Which card? | [FLSUN's Q5 example](https://github.com/Flsun3d/Flsun_Speeder_Pad/blob/main/README.md#building-and-flashing-the-micro-controller) uses FAT32 with 4,096-byte allocation units. The loader looks for an update at power-up. A change to `.CUR` is a usual sign of processing. It cannot confirm that the new program started. The checked card needs no reformat for this purpose. |
| Is the program too short? | FLSUN's [published file list](https://github.com/Flsun3d/Flsun_Speeder_Pad/tree/bb4bb2dcf55ee68572bbdf0c14a005d1be01e9a8/firmware/Q5-klipper) includes a 22,956-byte F103 update. This is evidence against a requirement to match the stock 472,082-byte length. It does not specify the limits of the installed loader. |
| Which outputs? | [FLSUN's Q5 pin assignments](https://github.com/Flsun3d/Flsun_Speeder_Pad/blob/bb4bb2dcf55ee68572bbdf0c14a005d1be01e9a8/firmware/Q5-klipper/printer.cfg#L26-L98) agree with the diagnostic for the four used step and enable signals, both heaters and both temperature inputs. The spare outputs are covered by the [board review](F103-diagnostic.md#startup-and-output-checks). The voltage at each connector is unmeasured. |

## Application layout and SD package

[Makerbase](https://github.com/makerbase-mks/MKS-Robin-Nano-V1.X#compare-between-robin-nano-v12-and-v13) specifies the F103VE and offset `0x7000` for V1.2. V1.3 uses the F407 and offset `0x8000`. The [ST memory table](https://www.st.com/resource/en/reference_manual/rm0008-.pdf#page=56) gives 2 KiB flash pages for the high-density F103. The [Cortex-M3 manual](https://www.st.com/resource/en/programming_manual/pm0056-stm32f10xxx20xxx21xxxl1xxxx-cortexm3-programming-manual-stmicroelectronics.pdf#page=35) describes the stack and reset vectors.

| Item | DIAG-01 and DIAG-02 |
| --- | --- |
| Reserved below the application | `0x08000000` through `0x08006FFF`. No program segment starts there. |
| DIAG-01 and rotation-only DIAG-02 | 38,956 bytes from `0x08007000` to `0x0801082C` exclusive. This spans pages 14 through 33, numbered from zero. It does not establish which pages the loader erases. |
| DIAG-02 Tools | 46,012 bytes from `0x08007000` to `0x080123BC` exclusive. Pages 14 through 36. |
| Entry | Stack `0x2000F690`, Thumb reset vector `0x0800F001`, vector table `0x08007000`. The [entry code](../diagnostic/f103/entry.S) sets MSP and VTOR before it calls C. |

| Build | File | SHA-256 |
| --- | --- | --- |
| DIAG-01 | Raw application | `3a33b50561587724044aea30039f4d7b7983149b56ca36537e90133157824f23` |
| DIAG-01 | SD candidate | `068a1359e855147cbc95ff2f0946ec61ce2455496980795c44935dacf074d6d0` |
| DIAG-01 | SD review ZIP | `d00413254f055b0e04cf689088f2eaa4c2c059300746bf08355009406cf2813f` |
| DIAG-02 | Raw application | `89c8378141ba05337f2a4fd3bf38d8556ba26287bb2084f2a1703edf6ce9053a` |
| DIAG-02 | SD candidate | `5aef7ddf9943f74baa950a8fdc9f8679bdb6635dee8873230209d68c87303faf` |
| DIAG-02 | SD review ZIP | `5463983d3c3efc772add568d08fcd20b4d24f868c0a5166c8d42ed70675898a0` |
| DIAG-02 Tools | Raw application | `de526bf56d9517c10f5095c8e71b9d89091f0417fe99087f17f36b25c9373637` |
| DIAG-02 Tools | SD candidate | `93fefbc97b5bd0d9b925d4f7fd08e35fc09854babebbc6432c8a7abe7df8a1d9` |
| DIAG-02 Tools | SD review ZIP | `cb33afde9c0ca41714c355490a23ea7fd3073c5749bfe1368113edc5bd678cb8` |

On 30 December 2026 the owner requested the DIAG-02 Tools update on the Q5 card. The 46,012 bytes read back from `Robin_nano.bin` matched the separate clean build and the SD candidate hash above. The existing 38,956-byte `ROBIN_NANO.CUR` kept its size and timestamp. This records the card copy only. Inserting the card can start an update at power-on. No printer connection, flash operation or boot of this build was part of the check.

The [raw archive](F103-diagnostic.md#build-and-test-offline) remains unchanged. Do not rename its binary for installation. The separate [offline packaging check](../reconstruction/diagnostic_update.py) uses the normal [Q5 build utility specified by Klipper](https://github.com/Klipper3d/klipper/blob/v0.14.0/config/printer-flsun-q5-2020.cfg#L1-L13). Only the reviewed OpenQ5 program is supplied to that utility. There is no Klipper runtime, vendor firmware or bootloader in the diagnostic.

Two independent calls to the pinned utility produced identical output. All populated flash sections match the linked vectors, instructions and constants. The output ZIP holds a `.candidate` file, a warning and checksums. No member has a name that requests an SD update. The emulator runs the reviewed ARM program. It does not emulate the vendor loader.

The [tests](../reconstruction/diagnostic_update_test.py) rejected 11 incorrect inputs or archive contents. Eight privileged starts covered MSP and PSP on entry, both initial interrupt masks, and cold or retained register and RAM state. They checked vector relocation, stack bounds, clock gates, debug trace release, status output and the existing 13 output checks. Real watchdog timing, electrical pin states and the period before the first instruction remain unknown.

## Recovery plan for a later bench test

**Before a first installation**, keep an intact recovery copy separate from the test card. Keep the known working build, the matching stock application, the last calibration report and printer settings. The update can replace the existing `.CUR`. Do not rely on that file as the only backup.

| Recovery option | Recorded evidence |
| --- | --- |
| Return to the last observed working build | First choice for this machine. The local `build/GRID10/Robin_nano.bin`, 472,992 bytes, matches the [GRID10 F103 test record](GRID10.md#offline-validation) and the successful card write. SHA-256 `18668bfa882658acdbe141eb7e58f48bc131cf20350e2ed31c216ae1ede8d674`. |
| Return to factory software | [FLSUN Q5 default firmware](https://flsun3d.com/pages/q5-support). The single entry `Robin_nano.bin` in the local `FLSUN-Q5-V1.2-F103-stock-2.5.zip`, 472,082 bytes, matches the [stock 2.5 F103 reference](VERIFICATION.md#image-under-test). SHA-256 `a0c1e2858707c84b01eae83b5e3d8a78096fc50ae96ce39f51268cda07c162fc`. |

Both checks on 29 December 2026 used the application bytes for SHA-256 only. The stock file was hashed directly from its ZIP stream. These checks identify the local files, not a future card copy. The files are outside version control. Recheck the intended file if it changes or is rebuilt.

**If the application fails but the SD loader still works**, the recovery route is a separate, verified F103 application using the same Q5 SD update path. The power-on updater runs before the application. This does not require the broken application to answer commands. For an authorized recovery, the card root should contain only one update target, the chosen recovery application under the Q5 F103 name. Leave out configuration resets, unrelated images, fonts and display assets for an application-only rollback. Do not copy the full dual-target factory archive to the card.

**If the loader processes a file**, check application identity separately. The new diagnostic reports `FIRMWARE_NAME:OpenQ5 F103 DIAG-02 TOOLS UNVERIFIED` and shows `OPENQ5`, `DIAG 02`, uptime and six menu buttons. GRID10 reports `FIRMWARE_NAME:Robin Q5-2.6-GRID10-F103`. A blank screen alone does not establish a loader failure. For rollback, confirm the expected identity again after a normal startup without an update pending. Restoring an application does not restore EEPROM, the mesh or Z offset. Check [calibration compatibility](GRID10.md#storage-and-rollback) before any return to service.

**If a known good Q5 file is ignored**, stop before trying another board family, a generic loader or an erase. Check whether the file is in the root, has the correct extension and matches the intended recovery build. A card fault, incompatible file and a damaged loader require different repairs. A second known good card can help isolate a media fault during an authorized bench test.

**If the SD loader cannot start**, an application ZIP alone cannot restore it. [Makerbase documents SWD service](https://github.com/makerbase-mks/MKS-Robin-Nano-V1.X/blob/master/Bootloader/README) with an ST-LINK or J-LINK for V1.2. Its V1.2 reference is `Robin_nano35_boot_200608.hex`. The name of this service file does not select the Q5 application filename. Its equivalence to the factory Q5 loader is unconfirmed. The vendor procedure can erase the chip. Confirm the board suffix, service image and recovery equipment with the manufacturer or a repair service before any such work. No programmer or tested service backup was available for this review.

### Why the USB socket is not the fallback

In both the [V1.2_003 drawing](https://github.com/makerbase-mks/MKS-Robin-Nano-V1.X/blob/master/hardware/MKS%20Robin%20Nano%20V1.2_003/MKS%20Robin%20Nano%20V1.2_003%20SCH.pdf) and [V1.2_004 drawing](https://github.com/makerbase-mks/MKS-Robin-Nano-V1.X/blob/master/hardware/MKS%20Robin%20Nano%20V1.2_004/MKS%20Robin%20Nano%20V1.2_004%20SCH.pdf), sheets 1 and 7 show the USB socket feeding a serial bridge connected to PB10 and PB11 (USART3). DTR couples to RESET through C24. Opening a port can cause a reset. The MCU's PA11 and PA12 go to endstops. The [ST system bootloader table](https://www.st.com/resource/en/application_note/an2606-introduction-to-system-memory-boot-mode-stmicroelectronics.pdf#page=41) lists USART1 for the high-density STM32F10xxx. The factory loader cannot use that serial path. The [experimental USB updater](F103-usb.md) requires its own one-time SD installation. It can start a confirmed application if the updater is still responsive. Retain the SD recovery copy. The [first USB test](F103-usb.md#first-hardware-test) installed B and selected it again through the running monitor. A cold boot, recovery from failed programming and return to a previous application after a failed trial still need hardware tests.

Sheet 1 of both V1.2 drawings identifies J11 as the SWD header with SWDIO, SWCLK, RESET, 3.3 V and ground. The connector diagrams in the Makerbase service README are labeled V1.3. The actual board suffix and connector orientation still need confirmation. Do not use a V1.3 diagram as a wiring instruction for this printer.

## Remaining hardware checks

1. Keep the verified recovery files separate from the test medium. Arrange access to board service if a failed loader would leave the machine unavailable.
2. Plan an isolated controller test with heater and motor loads disconnected. Verify the fitted board, output polarities and the off levels at reset and through the loader interval. Firmware cannot enforce those levels before it starts. Never work on energized printer wiring.
3. A separate bench test is still needed for inactive outputs and the return to a known working application. The [diagnostic safety tests](F103-diagnostic.md#startup-and-output-checks) cover software behavior only. Neither display status nor serial text can measure heater power.

## Repeat the offline check

Use the [reviewed build and Python environment](F103-diagnostic.md#build-and-test-offline). The build dependency is the original [Klipper v0.14.0 packaging utility](https://github.com/Klipper3d/klipper/blob/v0.14.0/scripts/update_mks_robin.py) at `build/diagnostic-f103/tools/klipper-v0.14.0/update_mks_robin.py`. Preserve its bytes. The expected SHA-256 is `3a31d672edc333b79345be753906e88f069b782504a18310632b73d690c57811`. The checker reads the exact local review ZIP and rejects another program or utility. It does not download the tool.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/diagnostic_update.py
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/diagnostic_update_test.py
```

The check saves `build/diagnostic-f103/diag-02-tools/OpenQ5-F103-DIAG-02-TOOLS-UNVERIFIED-SD-REVIEW.zip`. Neither command accepts a file, drive letter or device argument. The earlier packages remain in their original directories. See commit `97692674` for DIAG-01 and `7a69f79c` for the first DIAG-02 build. Keep the review archives off removable media.
