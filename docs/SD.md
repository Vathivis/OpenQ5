# F103 SD configuration test

After you build the community candidate, run this test from the repository root.

```powershell
uv run --python 3.15.3 sd_fixture.py
```

[sd_fixture.py](../sd_fixture.py) loads `build/F103-community.candidate` and checks it against its build report. It runs the ARM function `configured` in [config.h](../config.h) on simulated FAT16 and FAT32 volumes. It does not need a card or a printer.

## What runs

The test calls the original drive registration routine at `0xb18c`. It checks that drive 1 points to the volume at `0x20009308` through RAM address `0x2000b3c8`. The stock card context starts at `0x200090e0`. The test also runs the registration and reopen instructions at `0x28ee6` through `0x28efa` with that context. The file name in the root directory is the short name for `Q5.CFG`.

- **FAT16** starts with a mounted volume. The directory occupies sector 33. The file starts at sector 34.
- **FAT32** starts with a registered, unmounted volume. The original code mounts a simulated 64 MiB partition on the first open. It reads the master boot record at sector 0, boot sector 2048, free-space information sector 2049, root directory sector 4128 and file sector 4129. A second open reads only sector 4129.

| F103 file offset | Operation | Test behavior |
| --- | --- | --- |
| 0xb1d0 | Open | The original code resolves `1:/Q5.CFG` with read mode 1. |
| 0xb938 | Read | The original code requests up to 65 bytes and reports the number read. |
| 0xc490 | Close | The test checks that the same file object is closed after every successful open, including a failed read. |
| 0x29d56 | Read sectors | The fixture supplies a 512-byte sector or returns a disk error. An unexpected drive, sector or count fails the test. |
| 0x396d4 | Initialize card hardware | The fixture returns control to the stock drive initializer without hardware access. |

The file calls run unmodified. At the sector boundary, registers R0 to R3 contain the drive, destination buffer, sector number and sector count. The fixture returns zero for success or one for a simulated disk error. The test checks that no entries remain in the file lock table at `0x2000b3a8`. Other printer operations use the existing [machine simulator](../mesh_test.py).

## Test results

The following results apply to both volumes with blank simulated EEPROM. A return value of zero stops the survey. A nonzero value contains the grid width in the low four bits. Bit 4 selects the 89 mm ring.

| File or error | Expected result |
| --- | --- |
| `grid=9` and `rim=89` on separate lines | 25, which selects a 9×9 grid and the 89 mm ring |
| Missing file | 10, the default with no saved layout |
| Empty file | 0 |
| `grid=10` with a CRLF line ending | 10 |
| Valid 64-byte file with a width of 9 | 9 |
| Same 64 bytes followed by one extra byte | 0 |
| Root directory read error or file data read error | 0 |

Three more FAT32 tests inject errors during the mount. A failed master boot record or boot sector read returns zero. A failed free-space information read still permits a read of the valid file and returns 25. The two repeat reads check that the mounted volume and cached directory remain usable.

Use `sd_fixture.test_files()` to repeat the suite. For another test, use `reads = attach(machine, data)` for FAT16 or `reads = attach(machine, data, fat32=True)` for FAT32. Supply file bytes or use `None` to omit the directory entry. To simulate a sector read error, add `fail=ROOT` or `fail=FILE` for FAT16. Use `ROOT32` or `FILE32` for FAT32. After the ARM call, `reads` contains the requested sector numbers in order.

The large-card test uses a sparse FAT32 volume with 7,600,000 sectors and eight sectors per cluster. It tests a partition and a whole-disk volume. The first directory cluster is full. The file is in a second, noncontiguous cluster. With one other file open, the config read preserves the lock and stream position. With both slots in use, the request fails. The next request succeeds after the streams close. A write request to the simulated card fails the test.

The tests do not establish normal boot registration, card detection, electrical behavior, timing, long file name handling or safe access during printing. [crosscheck.py](../crosscheck.py) independently verifies 12 file results and the order of sector reads with Ghidra.

## Trace limitation

The example selects 81 positions with no trace and with a basic-block trace. A global memory-write callback in Unicorn 2.1.4 causes the file name routine to skip the unconditional R7 clear at `0xacbc`. The result is a false missing-file report and a fallback to 100 positions.

[trace_check.py](../trace_check.py) reproduces the problem with a short Thumb function that has a conditional store. With the global callback, conditional execution bits remain set on return. The next unconditional clear leaves R7 at 7. Both control runs clear R7. For the survey, the controls agree on the file reads, move list, reports and EEPROM bytes. They show 864 stack bytes written and a maximum observed depth of 872 bytes at block entries. These values exclude actual card I/O, other callers and interrupts. Do not use the global write trace for these checks.
