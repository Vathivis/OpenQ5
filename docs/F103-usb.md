# OpenQ5 F103 USB updates

**Experimental. No hardware update has been tested.** This target is for the Q5 Robin Nano V1.2 with a 512 KiB STM32F103. DIAG-02 Tools has no firmware receiver. A first installation via the working SD route is necessary. Do not copy a raw ELF, raw binary or USB bundle to the card.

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
