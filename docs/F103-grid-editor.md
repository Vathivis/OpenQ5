# Edit the OpenQ5 survey grid

Open [q5-grid.html](../tools/q5-grid.html) in a browser. If you are on GitHub, download the HTML file first. The editor runs from one file. It needs no installation, web service or printer connection.

1. Select **Open Q5.CFG** to read an existing file, or start with the default 10 × 10 grid.
2. Use **−** and **+** to choose 5 through 13 points per side. The total is 25 through 169 points.
3. Choose **Uniform** for equal ring spacing or **89 mm inner** to put the second outer ring at 89 mm. The outer ring stays at 95 mm.
4. Switch on **Show path** to see the scan order. Point at a dot or tap it to see its number and coordinates. With the plot in focus, the arrow keys move one point. Page Up and Page Down move one row in the scan. Home and End select the first and last points.
5. Check the text and byte count. Select **Save Q5.CFG**. The browser saves a new file. If it adds a number to the filename, keep the exact name `Q5.CFG` when you use the file.

The diagram uses X to the right and Y up. Numbers start at 1 in the order of travel. The first point on a 10 × 10 grid is X −67.175 mm, Y −67.175 mm. Every second row runs in the opposite direction. The displayed coordinates come from the integer positions in units of 1/80 mm. The line shows the visit order, with no speed or clearance information.

## File format

The native [F103 reader](../firmware/f103/profile.c) accepts one required `grid` line and an optional `rim` line. The following file selects 169 points.

```ini
grid=13
rim=89
```

Use plain ASCII. Each line ends with LF or CRLF. The final line ending is optional. Integer values can have leading zeros. The editor writes the grid first, removes leading zeros and ends each line with LF. The above file takes 15 bytes. The reader rejects files longer than 128 bytes, duplicate keys, spaces, comments, blank lines, a byte order mark and any other command. For uniform spacing omit the second line. A value of `rim=0` is invalid.

If an import fails, the editor shows the error and keeps the previous preview. On the controller, an invalid file makes the card profile unavailable. A readable card with no profile uses 10 × 10 and uniform spacing.

**Compatibility.** This editor targets the native OpenQ5 F103 application. The earlier [2.8 CFG experiment](COMMUNITY.md) only accepts sizes through 10 and has its own file limit. Do not use the limits of that experiment for the native application. This file does not install firmware.

## Try a profile

To preview a local G-code file with the survey on your PC, use the [offline job checker](F103-job-preview.md). Use `--profile Q5.CFG --correct` to apply the simulated map from the first move.

For the [native controller](F103-controller.md#set-the-grid), the file belongs in the root of the SD card. The controller reads the file when it mounts the card. The grid is for the survey simulation. There is no physical probing, heating or calibration write.

For a temporary preview on DEV-05 through DEV-14, the PC client can use the local file without moving the card. The following command **opens the specified USB port**. Opening the port can reset the control board. Use the actual Q5 port and file path.

```powershell
uv run --python 3.15t reconstruction/controller_client.py grid --profile Q5.CFG --port COM7
```

The client validates the bytes before it looks for the adapter. It constructs one `SIM PROFILE` request from the two numbers. It sends no file text or print command. It checks the number of virtual contacts, the extruder step count, the locks and the card profile before and after the survey. Use either the profile or the existing `--grid` and `--rim` options. Without any of these options, the grid command uses the current card profile.

On DEV-09 and later, a completed survey replaces the [simulated map in RAM](F103-reference.md#use-a-completed-grid-in-a-file-preview) and switches correction off for the next preview. `SIM MAP?` reports that map. `M503` still reports the card settings. Neither command changes the physical calibration.

## DEV-14 temporary grid on the Q5

The [repository example](../Q5.CFG) selects `grid=9` and `rim=89`. The PC read this file and sent the two settings to DEV-14 in slot A. The Q5 calculated 81 virtual contacts in 30.1 seconds. The following results matched the linked ARM program in the emulator.

| Report | Result |
| --- | --- |
| Virtual job | 2 commands, 8 bytes, 214,179 ticks |
| Simulated elapsed time | 268,579 ms |
| Simulated X, Y, Z and extruder steps | 170,906 / 164,366 / 134,760 / 0 |
| Profile before and after | `Q5 grid=10 rim=0 source=DEFAULT` |
| Model map after the run | `SIM GRID 9X9 RIM 89 NEXT OFF FILE NONE` |

The map was in RAM with correction off. The Q5 reported both targets and both power readings at zero, no serial errors or dropped bytes, and no new switch contacts. The test did not read an actual `Q5.CFG` from the printer card, move a tower or measure the bed. The model step totals describe a simulated path only.

## Offline verification

The following command needs Node.js and the project Python packages. It does not open a serial port, use a physical SD card or contact the printer.

```powershell
uv run --offline --python 3.15t reconstruction/grid_editor_test.py
```

The [test](../reconstruction/grid_editor_test.py) runs the JavaScript from the editor, the PC parser and both linked ARM slots of DEV-13 and DEV-14. It compares 7,435 byte sequences. It mounts all 18 exported profiles on a simulated FAT32 card and compares all 1,578 point indices and coordinates with the serial `GRID?` report in each slot. A final invalid profile must clear the preceding card result. A separate client test uses a local 13 × 13 file while the virtual card has a 7 × 7 grid.
