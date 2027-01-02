# OpenQ5 F103 USB updates

**Experimental. [One Q5 completed a USB update from A to B](#first-hardware-test).** This target is for the Q5 Robin Nano V1.2 with a 512 KiB STM32F103. DIAG-02 Tools has no firmware receiver. A first installation via the working SD route is necessary. Do not copy a raw ELF, raw binary or USB bundle to the card.

The [Q5 USB wiring](F103-recovery.md#why-the-usb-socket-is-not-the-fallback) connects the CH340 to USART3. The factory system loader for this F103 uses USART1. The updater runs inside OpenQ5 and leaves the original SD loader in place. It uses no vendor image, SD writes or option byte changes.

| Address range, inclusive | Purpose |
| --- | --- |
| `08000000–08006FFF` | Existing SD bootloader. Outside this build. |
| `08007000–08011FFF` | OpenQ5 vectors, unused gap and resident updater. Code begins at `0800F000`. |
| `08012000–08045FFF` | Slot A |
| `08046000–08079FFF` | Slot B |
| `0807A000–0807FFFF` | Excluded from both slots |

Each slot reserves 512 bytes for metadata and has 212,480 bytes for its application. The same source links twice because absolute addresses differ. This layout is for the diagnostic. A larger printer application needs a separate size and layout review.

The [build](../reconstruction/usb_f103.py) generates three ARM executables under `build/usb-f103/`. The bootstrap contains the resident updater and slot A. Only the updater can erase a page, and only in the inactive slot. The running trial can write its own confirmation halfword. See [ST PM0075](https://www.st.com/content/ccc/resource/technical/document/programming_manual/10/98/e8/d4/2b/51/4b/f5/CD00283419.pdf/files/CD00283419.pdf/jcr%3Acontent/translations/en.CD00283419.pdf#page=14) for the page erase and halfword program sequence.

The firmware starts with all existing output checks. It uses the two slots to keep the last confirmed application during an upload. Each new application must pass a checksum and vector check and start as a trial. A power cycle before confirmation selects the previous valid build. The host must verify the trial before it requests confirmation.

Use only a trusted PC and a physically controlled USB connection. The CRC detects transmission errors. It cannot authenticate the sender. The firmware does not offer a general memory reader, arbitrary address writer, mass erase command or bootloader replacement. A CPU fault or power loss during an actual flash operation needs a separate hardware review. Keep an independent SD recovery copy.

## First hardware test

The owner installed USB1 by SD on 30 December 2026. A query on the Q5 returned `APP A`, sequence 1, length 15,432 and CRC `DF8068BB`. The diagnostic reported heat and motion locked.

The first client sent each line in one write. The printer rejected some commands with `ERR LINE`. A 36-byte RAM header passed when split into smaller writes, but sending four characters per write still failed on a full data block. That client used a 1.2 ms delay per character for text commands and 2.4 ms for transfer packets at 115200 baud. The [current PC client](#faster-usb-transfers-on-the-q5) uses a separate setting for data blocks.

The first complete RAM transfer took 96.63 seconds including the application handoff and checks. The receiver accepted all 61 blocks of the B image and returned `CHECKED 2AE01C44`. The client restarted the original default and read back `APP A`, sequence 1, CRC `DF8068BB` and the diagnostic locks. The `recover` command also returned from the monitor to A after an earlier rejected transfer.

The first flash test used the same diagnostic linked for slot B. The PC first repeated the RAM test and confirmed A was still the default. The updater then accepted the B image over USB. About 192 seconds after the start of the combined test, it returned `STAGED 2AE01C44` and started B as a trial. The trial reported the expected image, identity and locks.

The first confirmation timed out. Two queries still showed `TRIAL`. In a new serial session we checked the exact trial, identity and locks again. We shortened the delay between confirmation characters to 0.65 ms and received `OK K`. The client re-entered the monitor, read `BOOT B` and started the selected default. The application returned `APP B`, sequence 2, length 15,432, CRC `2AE01C44` and `OK`. A separate USB connection confirmed the same result and both locks.

The transfer required a separate confirmation step on this first test. The PC client now uses the shorter interval for confirmation and rechecks the trial automatically after a timeout. We tested the automatic retry in the simulator. No second hardware flash was needed.

This verifies a USB installation and software restart on one Q5. We did not test a cold boot, a failed trial on hardware, loss of power during programming or physical recovery. The CRC came from the board. The PC did not read back the full flash contents.

## Native application update

The [DEV-01 hardware record](F103-native.md#first-hardware-result) covers the reverse direction, from B to A. On the first attempt the PC stopped after the last data block. The monitor returned to B. On the repeat the client reassembled a split checksum reply, checked the trial and verified A through the selector and a fresh serial session. The monitor did not change. This test did not interrupt power or force a failed trial on the board.

The [DEV-02 test](F103-native.md#dev-02-hardware-result) moved from DEV-01 A to DEV-02 B. Both the RAM check and the flash readback returned CRC `1193B824`. Confirmation, selector restart and an independent connection all reported sequence 4. The monitor stayed in place.

The [DEV-03 test](F103-native.md#dev-03-hardware-result) moved from DEV-02 B to DEV-03 A. The Q5 verified CRC `E1AB8AC2` and reported sequence 5 after confirmation, selector restart and an independent watchdog reset. The original USB1 monitor stayed in place. DEV-02 was then available in B.

The [DEV-04 test](F103-controller.md#q5-hardware-result) moved from DEV-03 A to DEV-04 B. RAM and flash checks matched `AB4055B1`. Confirmation and a new connection showed sequence 6. The controller completed both simulations with heaters and motors locked. DEV-03 was the backup at that point.

The [DEV-05 test](F103-timing.md#q5-hardware-result) moved from DEV-04 B to DEV-05 A. RAM and flash checks matched `A672C938`. Both the selector and a separate connection showed sequence 7. The printer completed the timed paths and the 169-contact simulation with actuator outputs locked. DEV-04 stayed in B at that point.

The [DEV-06 test](F103-timing.md#dev-06-board-result) moved from DEV-05 A to DEV-06 B. The monitor checked the RAM copy and staged image against `4DA92550`. The selector and separate USB sessions showed B, sequence 8. The straight paths passed. Two timed circles stopped on the sensor deadline. All of these tests used locked outputs.

The [DEV-07 update](F103-direction.md#dev-07-hardware-result) used the shorter data delay for the RAM check and for slot A. The 53,968-byte image passed both CRC checks. All 422 data requests completed on the first attempt. The PC confirmed A, sequence 9, after a trial and another start through the selector. The transfer and checks took 273.52 s after preflight. DEV-06 stayed in B at that point. The PC did not send a motor command during the update.

The [DEV-08 update](F103-sensing.md#dev-08-hardware-result) moved from A to B. The selector confirmed sequence 10, CRC `F101197D`, after the trial. A second restart using the watchdog also selected DEV-08. Slot A retained DEV-07.

The [DEV-09 update](F103-reference.md#dev-09-hardware-result) moved from B to A. The Q5 confirmed sequence 11 and CRC `EB5BF907`. The selector restarted A after the trial and after the watchdog reset. Slot B retained DEV-08.

The [DEV-10 update](F103-park.md#q5-hardware-result) moved from A to B. The RAM check and the write pass returned CRC `998759DE`. The Q5 confirmed B at sequence 12. A retained DEV-09.

The [DEV-11 update](F103-full-home.md#q5-hardware-result) moved from B to A. The Q5 confirmed sequence 13 with CRC `F20BF120` and restarted from the same slot after a watchdog test. B retained DEV-10.

The [DEV-12 update](F103-full-home.md#dev-12-hardware-result) moved from A to B. The 60,744-byte application passed both CRC checks with `CF8FBC28`. The Q5 confirmed B at sequence 14. It restarted in B after the locked watchdog check and after the supervised homing cycle. A retained DEV-11.

The [DEV-13 two-pass build](F103-two-pass.md) has passed the modeled upgrade from DEV-12, a missing confirmation reply and fallback after a failed trial. The local bundle contains two 61,200-byte applications. At that point the board still ran DEV-12 in B.

The [DEV-28 update](F103-feed.md#dev-28-cold-and-warm-feeds) retained DEV-27 in A and confirmed DEV-28 in B. That installation used the 0.65 ms data delay. The first block transfers on that build used RAM only.

### DEV-29 on the Q5

The Q5 started with confirmed DEV-28 in B, sequence 28. The PC verified the RAM transfer and programmed 82,672 bytes in slot A. Both checks returned CRC `BED15A2D`. The client stayed in the default 8N2 block mode for all 323 blocks in each pass.

| Pass | First 256 bytes acknowledged | Last byte acknowledged | Time between those replies |
| --- | ---: | ---: | ---: |
| RAM | 2.624 s | 24.569 s | 21.944 s |
| Flash | 24.836 s | 101.052 s | 76.216 s |

Times start at the update request. The last column excludes the first block. The flash interval includes programming delays. The last acknowledgment precedes the final checksum, trial and restart.

The trial passed the identity, lock, ADC and panel checks. The PC saw A29 confirmed. On return to the monitor, the next status reply failed to parse. The client did not save that line, so the cause is unknown. A new read-only connection found the confirmed application in A29 with the expected length and CRC. The independent watchdog restart selected A29 again. There was no second installation. DEV-28 remained in slot B.

The [PC client](../reconstruction/usb_client.py) now distinguishes a confirmed slot from a verified restart. If the restart check fails, it reports the confirmed slot and sequence. A malformed status line appears in the error message. Check the current status before any further action. Do not reinstall. The [ARM regression](../reconstruction/usb_confirmation_test.py) substitutes a short reply at this point. It checks for one confirmation, no start command and an unchanged previous slot. The monitor later starts the new slot on its own.

## One-time SD installation

The [recovery record](F103-recovery.md) applies to this controller. Keep a separate known working SD recovery image. A physical rollback from this target still needs a test. Keep heater and motor loads isolated for the first bench test. A software status report cannot measure heater power.

1. Build the candidate offline. Check its size and SHA-256 against the table below. The build writes local files only. It never opens a serial port.
2. Only for an authorized installation, use the SD candidate at the root of the Q5 card as `Robin_nano.bin`. This name starts an automatic update on the next boot. Never overwrite a pending update. Check the copy before use.
3. After the SD update completes, look for the familiar DIAG-02 Tools menu. The screen and `M115` identity are unchanged. Use USB `status` to identify the new component. Expect `OpenQ5 USB APP A sequence 1 15432 bytes CRC DF8068BB OK` on a first installation. An early query can show `BOOT` during startup.
4. Run `check` first. It sends the complete other application through the receiver, checks the CRC in RAM and restarts the confirmed application. Verify the default slot and sequence are unchanged before a first write test.

The SD candidate includes the updater and slot A. It does not initialize slot B. If the board previously ran this updater, an existing confirmed B with a higher sequence could still win selection. Check the selected application before proceeding. Reinstalling the bootstrap is not a factory reset.

## PC commands

The default pair, `--release usb1`, installs the original DIAG-02 Tools. For a [native application](F103-native.md), specify the same reviewed local pair on both `check` and `install`. For example, `--release dev-28` requires the DEV-28 ZIP. Installation of DEV-28 requires a confirmed DEV-27. A `check` transfers to RAM and restarts the confirmed default. An `install` writes to the inactive slot. A ZIP with mismatched slots fails before transfer. DEV-03 contains [supervised checks](F103-bench.md). All checks that can activate an output require local confirmation and a live PC session. The updater does not start them.

Run these commands individually at the repository root. Select the Q5 CH340 port explicitly. The client uses 115200 baud with DTR and RTS off. By default, `check` and `install` use [8N2 on the PC](#faster-usb-transfers-on-the-q5). `status` and `recover` use 8N1. Opening the port can still restart this controller. Stop other serial clients first.

```powershell
uv run --offline --python 3.15t reconstruction/usb_client.py status --port COM7
uv run --offline --python 3.15t reconstruction/usb_client.py check --release usb1 --port COM7
```

The [PC client](../reconstruction/usb_client.py) reads `Q5?` to distinguish the monitor, a confirmed application and a trial. On the old firmware the client reports `USB updater unavailable`. The Q5 returned the original Tools identity and lock report during the first USB check. On USB1 the same `WRITES:OFF` text refers to printer settings and SD writes. The update protocol can program internal flash.

**The `install` command writes to internal flash.** This example installs the original USB1 diagnostic from its local ZIP. Do not disconnect power or USB during an update.

```powershell
uv run --offline --python 3.15t reconstruction/usb_client.py install --release usb1 --port COM7
```

The PC checks both SHA-256 values, selects the other slot and runs the RAM pass again. It sends 256-byte blocks, then checks the result of the flash readback. The updater writes the header last and starts a trial. The PC must see the expected slot, sequence, length, CRC, diagnostic identity and heater and motion locks before it requests confirmation. It then restarts the selector and verifies the default. For USB1, installing the same diagnostic in the other slot tests the update path without changing the displayed version.

If a trial fails a health check, the client tries to start the previous confirmed application. The receiver rejects lines with serial errors before it runs the command. The PC can repeat an explicitly rejected line. After requesting confirmation, the PC asks for the actual state. The board can reset after it writes the confirmation word and before the PC receives the reply. The PC accepts only the expected slot, sequence, size, CRC and `OK` state. If the monitor is already running, the PC uses the default it selected. A running application must go through the selector again. A timeout allows one confirmation retry only if two queries identify the same unconfirmed trial and its health checks pass again.

A missing startup greeting after `Q5RUN` causes a status query. The PC sends no second start request. It must see the confirmed application, its identity and its lock report before it reports success. An explicit device error still stops the operation.

After any error, run `status` before another action. For a responsive trial or monitor, the command below starts the confirmed default without an erase or a new confirmation.

```powershell
uv run --offline --python 3.15t reconstruction/usb_client.py recover --port COM7
```

Recovery does not undo a confirmed update. A reset before confirmation normally selects the old default. If both slots are invalid, the monitor reports `NO VALID SLOT` and refuses USB writes. If the monitor cannot run, use the separate [SD recovery route](F103-recovery.md). A change to the resident updater itself requires SD.

### Faster USB transfers on the Q5

The PC now sends a complete data line in one write. A full 256-byte block previously needed 531 writes for the command, offset, hexadecimal data, CRC and line ending. The PC uses two stop bits to leave more time between characters. A trial with one stop bit and no delay failed on this Q5. The resident USB1 monitor still uses one stop bit. No SD installation or firmware change is necessary for this change.

| PC option for `check` or `install` | PC framing at 115200 baud | Data transmission |
| --- | --- | --- |
| Default | 8N2 | One write per data line |
| `--quick-blocks` | 8N1 | One character per write, 0.65 ms delay |
| `--slow-blocks` | 8N1 | One character per write, 2.4 ms delay |

The PC waits for the correct offset after every block. If the receiver rejects a data line with `ERR LINE` or a reply times out, the PC retries the same data at 0.65 ms per character. A second such failure changes the delay to 2.4 ms. The slower rate stays in effect through the flash pass. The port stays open with the same stop bits. With the older options the client can slow down to 2.4 ms directly. A short write, wrong offset or incorrect CRC stops the transfer. Control commands and trial confirmation keep their original delays.

For a RAM check of a local DEV-28 package, use the actual Q5 port. The client reports the phase, bytes acknowledged and elapsed time since the initial port wait ended.

```powershell
uv run --offline --python 3.15t reconstruction/usb_client.py check --release dev-28 --port COM7
```

#### Measured on the same Q5 and PC

Both DEV-28 slot images contain 82,404 bytes. They have different link addresses and CRCs. The table compares the same 65,536-byte interval within the RAM pass. It excludes entry into the monitor, startup and final checks.

| RAM pass | At 16,384 bytes | At 81,920 bytes | Time for 64 KiB |
| --- | ---: | ---: | ---: |
| Previous 0.65 ms delay, B image | 41.1 s | 189.1 s | 148.0 s |
| New default, A image | 6.9 s | 24.4 s | 17.5 s |

The transfer rate over this interval increased by about **8.5 times**. A separate timed run sent all 322 data blocks once in 21.956 s. The receiver returned `CHECKED D5651059`. The complete command with the new default took 29.0 s including the startup wait, checksum and restart. Both runs returned to [DEV-28 B](F103-feed.md#dev-28-cold-and-warm-feeds), sequence 28, CRC `ECBD0A75`. Neither run wrote to flash.

The [ARM tests](../reconstruction/usb_test.py) check both transfer passes and a lost acknowledgment after a flash page write. The repeated packet did not cause a second erase or program operation. The updated command also completed a simulated DEV-27 A to DEV-28 B installation. The [DEV-29 hardware update](#dev-29-on-the-q5) took 17.449 s for the same 64 KiB of the RAM pass and 58.924 s for that interval of the flash pass.

### Shorter data delay

The following measurements used the earlier per-character modes. Use `--quick-blocks` to reproduce the 0.65 ms setting.

On the test Q5, a RAM-only check of the DEV-06 A image transferred 50,936 bytes in 113.45 s. All 199 block acknowledgments arrived on the first attempt. The monitor returned `CHECKED 3AD0A36B`. It restarted the unchanged DEV-06 B, sequence 8. The PC confirmed the locks, ADC and display. The complete session after the preflight took 115.81 s. The earlier DEV-06 B RAM transfer with 2.4 ms spacing used the same number of bytes and took 303.89 s. USB timing depends on the host and adapter.

```powershell
uv run --offline --python 3.15t reconstruction/usb_client.py check --release dev-06 --port COM7 --quick-blocks
```

This example checks RAM and restarts the selected application. It needs the local DEV-06 ZIP and a printer that already has the OpenQ5 USB1 monitor. Use the actual Q5 port.

## Reproduce the packages

Use the [diagnostic build environment](F103-diagnostic.md#build-and-test-offline) and the [pinned Klipper utility](F103-recovery.md#repeat-the-offline-check). The client uses pyserial 3.5. Run from the repository root with the dependencies cached locally.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/usb_package.py
```

The [packager](../reconstruction/usb_package.py) builds twice, compares the program bytes, executables and maps, runs the ARM tests and writes the local outputs under `build/usb-f103/`. The bootstrap check compares the packaged application sections and slot A with the linked program. `review.json` records hashes and the hardware test status.

| Local file | SHA-256 |
| --- | --- |
| `OpenQ5-F103-USB1-UNVERIFIED-SD.candidate` (61,000 bytes) | `35fa6b5fc14834b30531232d00257598d428467c2659576e2fd68535107d6a5b` |
| `OpenQ5-F103-USB1-UNVERIFIED.zip` (USB only) | `eeb439efeac0feb1f6fa765de31f6803b762414b479db59feaf2990ecb3a4c97` |

Build the original USB1 pair with the following command. For the native application, use the [separate build and test command](F103-native.md#build-and-test-offline). Review any new pair together with its source, slot hashes, CRC values, lengths and identity before adding a release in `usb_client.py`. The following build checks that the resident code still matches USB1. It generates the USB ZIP and `review-usb.json` without using the SD utility or replacing the SD candidate.

```powershell
uv run --offline --python 3.15t --find-links build/python-3.15t/wheels reconstruction/usb_package.py --usb-only
```

## Verification limits

The [offline tests](../reconstruction/usb_test.py) run the PC client against linked ARM code in a [peripheral model](../reconstruction/usb_model.py). They check A to B to A, both display controllers, exact flash contents, damaged headers, bad vectors, invalid ZIPs, lost replies, interruption before confirmation, simulated flash failures and a failed trial. They check all 13 actuator output latches and reject SD access during the transfer.

The [confirmation test](../reconstruction/usb_confirmation_test.py) runs the DEV-12 to DEV-13 transition in each direction. It restarts the linked monitor from the simulated flash contents before and after the two-byte confirmation write. Before that write it selects the previous application. After that write it selects the new application. The test removes the reply, substitutes a damaged ASCII line or the monitor greeting, and separately drops the final application greeting. It checks that only one confirmation and one start request were sent in each case.

```powershell
uv run --offline --python 3.15t reconstruction/usb_confirmation_test.py
```

The model does not execute the factory SD loader. It cannot verify USB bridge timing, real flash programming, brownouts, electrical output levels or actual rollback. The 30 December clean build from `f41c255e` reproduced all nine files. A separate clean build without the SD utility produced the same USB ZIP. The copy on the Q5 card matched the SD candidate by length and SHA-256. These results verify the files only. They do not change the stock reconstruction tracker.
