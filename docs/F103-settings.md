# F103 card settings in the emulator

The original card reader is missing. The [visible parser fragments](RECONSTRUCTION.md#sd-settings-parser) establish some comparisons and memory writes. The [OpenQ5 reader](../src/services/settings_reader.c) supplies the file handling and the [additional field table](../src/services/settings_fields.c) supplies RAM assignments. The two sources of evidence are separate. These tests run on simulated cards only.

## Which setting changes the grid?

* In the [automatic probe tests](../reconstruction/grid_service_test.py), `G32` with method 1 uses the configured grid size. Three and five points per side give 9 and 25 contacts. Method 0 gives three contacts.
* The delta `G33` test always probes 21 positions. The radius changes the spacing. The point count on the manual leveling screen has no demonstrated effect on this pattern.
* [Manual leveling](../reconstruction/thermal_config_points.py) displays three to five buttons. The screen limits the displayed count. It does not change the stored byte. Each button has its own X and Y coordinates. This test checks the queued text. It makes no claim that a given coordinate is in the printable area.

## Reading a file

The experimental link reads `1:/robin_nano_config.txt`. A missing file leaves unsuitable defaults in the original experiment. The independent builds reject a missing file before printer setup. The reader keeps the file on the card. It accepts a final line without LF by appending LF. It stops before motion setup on a read error, a zero byte or a line longer than 740 bytes including LF.

OpenQ5 accepts a UTF-8 byte order mark at the start of the file. The first `#` starts a comment, even on a line that also contains a value. The reader checks the length and zero bytes in the entire line before it removes the comment. The [file tests](../reconstruction/settings_fault_test.py) check these rules on FAT12, FAT16 and FAT32. They also check that a disabled diagnostic setting does not enable the test page and a disabled sensor setting causes no EEPROM write. The original parser tail searches the complete line for keys. The original file reader's comment rules remain unknown.

For the additional RAM fields, a line starts with `>`, the exact key, then a space, tab or colon. A `#` can start a trailing comment. Most invalid values leave the preceding value unchanged. The [integer tests](../reconstruction/thermal_integer_policy.py) check signs, whitespace and range limits. Format checks alone cannot validate a printer configuration. The [guarded emulator](F103-emulator.md#heater-checks-before-startup) adds an early check for six active sensor types. The original parser fragments have their own rules. For example, `>cfg_hardware_test_enable 1` enabled the test mode while the colon form `>cfg_hardware_test_enable:1` left it off.

The two simulators that check each sensor sample window require both `MAX_EXTRUDER_TEMP` and `MAX_HEATED_BED_TEMP` in the current file. They clear earlier limits before reading the file and before parsing each recognized limit. A missing limit or an invalid last value stops setup with status 9. A valid setting later in the file can correct a previous entry. The [heater tests](F103-emulator.md#heater-checks-before-startup) use a single tool, a bed and two type 1 sensor tables. The test values are for simulation only.

The [staging tests](../reconstruction/thermal_settings_staged.py) verify that a read, line or close failure leaves the retained EEPROM and SPI values unchanged by the profile. The reader holds up to 1,536 bytes of write requests, including four bytes per record. The [capacity test](../reconstruction/settings_fault_test.py) accepts the exact limit and stops one byte above it on FAT12, FAT16 and FAT32. Duplicate records retain their file order. RAM can already have changed at the stop. There is no rollback after writing starts.

## Additional display fields

The [display tests](../reconstruction/thermal_display_settings.py) check these 19 settings separately from the [111 earlier fields](../reconstruction/thermal_provider_fields.py). The addresses below are hexadecimal offsets from `0x2000a22c`. They follow the observed consumers. The original assignment code and accepted input formats are unknown.

| Key | Offset | OpenQ5 input and observed use |
| --- | --- | --- |
| `cfg_language_type` | 85 | Byte. [Language selection](../reconstruction/thermal_config_language.py) can copy this value to the active catalog at 84 when multiple languages are off. |
| `cfg_leveling_mode` | c1 | Byte. Mode 1 selects automatic leveling. Mode 2 hides the button on page 31. |
| `cfg_point_number` | c2 | Byte. Number of manual leveling buttons. |
| `cfg_point1` through `cfg_point5` | c4, cc, d4, dc, e4 | Two signed 32-bit decimal integers separated by a comma. Both must parse before either coordinate changes. |
| `setmenu_func1_display` | 9b | Byte. A value of 1 adds a button on menu 12. |
| `moreitem_pic_cnt`, `morefunc_cnt` | 9a, c0 | Bytes. The [menu tests](../reconstruction/thermal_config_commands.py) distinguish the seven buttons on menu 24 from the five slots on menu 27. |
| `cfg_background_color`, `cfg_title_color` | 04, 08 | Background and title. |
| `cfg_state_background_color`, `cfg_state_text_color` | 0c, 10 | Status background and text. |
| `cfg_filename_background_color`, `cfg_filename_color` | 18, 14 | File buttons. The RAM order is reversed relative to the retained values. |
| `cfg_printingstat_word_background_color` | 1c | Background of the tool label on the home and print pages. |
| `cfg_BUTTON_3D_effects` | 92 | Byte. A value of 1 preserves the button effect. |

All seven [color fields](../reconstruction/thermal_config_colors.py) take `0x` or `0X` followed by six hexadecimal digits. The service fills RAM only for these 19 keys. Later application code can save its own settings.

## Remaining settings

The [earlier list of 42 keys](../reconstruction/thermal_missing_settings.tsv) records the active lines and candidate text locations. Of these, 23 still have no OpenQ5 assignment.

| Count | Keys | Missing evidence |
| ---: | --- | --- |
| 3 | `CURRENT_VREF_XY`, `CURRENT_VREF_Z`, `CURRENT_VREF_E` | No verified destination or device operation. |
| 2 | `cfg_leveling_z_speed`, `cfg_leveling_xy_speed` | Two nearby fields have speed defaults. Changing them did not change the point commands. |
| 2 | `setmenu_func2_display`, `cfg_printingstat_word_color` | Stored candidates lack a confirmed drawing operation. |
| 1 | `cfg_auto_leveling_cmd` | Dialog 17 reads 201 bytes at SPI offset `0xeb4`. Its connection to this file key is unknown. |
| 2 | `setmenu_func1`, `setmenu_func2` | The defaults include commands. The association of file text with the stored commands is unknown. |
| 7 | `moreitem_button1_cmd` through `moreitem_button7_cmd` | Seven readers use records spaced by `0xcc` bytes. The encoding of file commands is unknown. |
| 6 | `morefunc1_cmd` through `morefunc6_cmd` | Four matching key strings and five readers are known. A sixth reader has not been identified. |

The separate screen orientation key also stays unapplied. The recovered fragment produces a byte. Its destination is missing. A startup read from SPI offset `0x104e` alone cannot establish that connection.
