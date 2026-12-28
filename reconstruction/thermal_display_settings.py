"""Independent RAM locations and samples for the new OpenQ5 display inputs."""
from struct import pack
from typing import NamedTuple

from grid_service_test import MIRROR, UI, boot as start_profile, check_motion
from machine import require
from profile_provider_test import test_card
from sd_profile import read_config
from thermal_provider_fields import FIELDS as BOOT_FIELDS, Lines, entry
import thermal_provider_missing as old
import thermal_settings_persistence as boot


class Field(NamedTuple):
	key: str
	ui: int
	kind: str
	profile: int | tuple
	sample: int | tuple

	def packed(self, value):
		if self.kind == "point":
			return pack("<ii", *value)
		return pack("<I" if self.kind == "color" else "<B", value)

	def text(self, value):
		if self.kind == "point":
			return b"%d,%d" % value
		if self.kind == "color":
			return b"0x%06X" % value
		return str(value).encode()


# Follows the consumers in 94, 95, 97 and 98. The filename colors
# have a different order here than in the retained mirror.
FIELDS = (
	Field("cfg_language_type", 0x85, "byte", 3, 7),
	Field("cfg_leveling_mode", 0xc1, "byte", 1, 0),
	Field("cfg_point_number", 0xc2, "byte", 5, 4),
	Field("cfg_point1", 0xc4, "point", (50, 50), (41, 52)),
	Field("cfg_point2", 0xcc, "point", (180, 50), (183, 54)),
	Field("cfg_point3", 0xd4, "point", (180, 180), (185, 176)),
	Field("cfg_point4", 0xdc, "point", (50, 180), (47, 178)),
	Field("cfg_point5", 0xe4, "point", (150, 150), (109, 110)),
	Field("setmenu_func1_display", 0x9b, "byte", 1, 0),
	Field("moreitem_pic_cnt", 0x9a, "byte", 4, 7),
	Field("morefunc_cnt", 0xc0, "byte", 2, 5),
	Field("cfg_background_color", 0x04, "color", 0, 0x0102d3),
	Field("cfg_title_color", 0x08, "color", 0xffffff, 0xc40506),
	Field("cfg_state_background_color", 0x0c, "color", 0, 0x07b809),
	Field("cfg_state_text_color", 0x10, "color", 0xffffff, 0xaa0b0c),
	Field("cfg_filename_background_color", 0x18, "color", 0, 0x0dde0f),
	Field("cfg_filename_color", 0x14, "color", 0xffffff, 0x1011a2),
	Field("cfg_printingstat_word_background_color", 0x1c, "color", 0, 0xf31415),
	Field("cfg_BUTTON_3D_effects", 0x92, "byte", 0, 1),
)
TABLE = {f.key: f for f in FIELDS}


def line(f, text):
	return b">"+f.key.encode()+b":"+text+b"\r\n"


def set_value(ui, f, value):
	data = f.packed(value)
	ui[f.ui:f.ui+len(data)] = data


def profile(directory):
	items = old.rows()
	require(len(FIELDS) == len(TABLE) == 19)
	remaining = {row["key"] for row in items}-TABLE.keys()
	require(len(remaining) == 23 and sum(row["type"] == "script" for row in items if row["key"] in remaining) == 16)
	ignored = []
	for row in items:
		if row["key"] in remaining:
			key = old.prefix(row)
			sep = b"" if key.endswith(b":") else b"\t"
			ignored.append(key+sep+old.TYPES[row["type"]][1]+b"\r\n")
	ignored.extend(b">"+key.encode()+(b"" if key.endswith(":") else b" ")+b"2\n" for key in old.EXTRA)
	ignored.extend((b">cfg_screen_overturn_180:0xEE\n", b">cfg_screen_overturn_180 1\n"))
	supplied = {}
	if directory is not None:
		data = old.profile(read_config(directory), items)
		for row, raw in zip(items, data, strict=True):
			if row["key"] in TABLE:
				supplied[TABLE[row["key"]]] = raw
			else:
				ignored.append(raw)
		require(len(supplied) == 19)
	return ignored, supplied


def files(sections, entries, groups):
	adapter = entry("openq5_resume")
	count = 0
	for lines, ui in groups:
		for clusters, kind in old.CARDS:
			data = b"".join(lines).rstrip(b"\r\n")
			result = test_card(sections, entries, adapter, data, clusters, kind)
			require(result == (bytes(ui), bytes(2048), 0, []), clusters, kind, len(lines))
			count += 1
	return count


def current(b):
	return {f.key: bytes(b.u.mem_read(UI+f.ui, len(f.packed(f.sample)))) for f in FIELDS}


def live(sections, entries, fmt, lines, values):
	# A valid retained image keeps factory initialization writes out
	# of the comparison. Two preloaded heat managers act as controls.
	chip = boot.seed(sections, entries, fmt)
	reference = boot.start(sections, entries, fmt, chip, None)
	before = current(reference)
	b = boot.start(sections, entries, fmt, chip, b"".join(lines))
	require(current(b) == values and not boot.writes(b) and b.eeprom == chip)
	require(b.m.read(UI+0x84, 1) == chip[0x608] == 3)
	boot.managers(b, (1, 1))
	again = boot.start(sections, entries, fmt, bytes(b.eeprom), None)
	require(current(again) == before and not boot.writes(again) and again.eeprom == chip)
	# Exercise the real continuation that can persist a language code.
	# The recovered key turns multiple languages off for this start.
	data = b">cfg_multiple_language 0\n"+b"".join(lines)
	b = boot.start(sections, entries, fmt, chip, data)
	require(current(b) == values)
	code = values["cfg_language_type"]
	expected = bytearray(chip)
	expected[0x7a4] = 0
	expected[0x608] = code[0]
	require(boot.writes(b) == [("nv_write", 0x7a4, b"\0"), ("nv_write", 0x608, code)])
	require(b.u.mem_read(MIRROR, 2048) == b.eeprom == expected)
	require(b.m.read(UI+0x84, 1) == code[0])
	again = boot.start(sections, entries, fmt, bytes(b.eeprom), None)
	require(current(again) == before and not boot.writes(again) and again.eeprom == expected)
	require(again.m.read(UI+0x84, 1) == code[0])
	boot.managers(again, (1, 1))
	return 7


def records(f):
	prefix = b">"+f.key.encode()
	valid = f.text(f.sample)
	for delimiter, tail in ((b" ", b"\r\n"), (b"\t", b" # value\r\n"), (b":", b""), (b"\t :\t", b" \t # value\n")):
		yield prefix+delimiter+valid+tail, f.sample
	for wrong in (b" "+prefix, b"#"+prefix, prefix.swapcase(), prefix+b"_more", prefix[:-1]):
		yield wrong+b":"+valid, None
	for bad in (b"", b" ", b"++1", b"1 2", b"=1", b"+ 1", b"#not-a-value", valid+b"mm", valid+b",1"):
		yield line(f, bad), None
	if f.kind == "point":
		for bad in (b"1", b",2", b"1,", b"1,,2", b"1,2,3", b"++1,2", b"1,+-2", b"1,- 2",
				b"1.0,2", b"1,2.0", b"1,#2", b"1, 0x10"):
			yield line(f, bad), None
	elif f.kind == "color":
		for bad in (b"0x", b"#000012", b"0x1234G6", b"0x-12345", b"0x00 0000", b"0xabcdef0"):
			yield line(f, bad), None
	else:
		for bad in (b"-1", b"-0", b"256", b"1.0", b"0x10", b"+1.0", b"- 1", b"\v1"):
			yield line(f, bad), None


def limits(cases, f):
	if f.kind == "color":
		for text in (b"0x000000", b"0XFFFFFF", b"0XedBA09", b"0xaBcDeF", b"0x010000", b"0x000001"):
			cases.apply(line(f, text), f, int(text, 16))
		for bad in (b"123456", b"0x12345", b"0X1234567", b"+0x123456", b"0X 123456", b"0xA\tBCDEF",
				b"0xAABBCCDD", b"0xAABBC\xff", b"0xABC#EF", b"0XABCDEFG"):
			cases.apply(line(f, bad))
		cases.apply(line(f, b"0x"+b"a"*600), error=34)
		for pos in range(6):
			raw = bytearray(b"0xAaBb09")
			raw[pos+2] = ord("g")
			cases.apply(line(f, raw))
		return
	if f.kind == "byte":
		for value in (b"+0", b"001", b"2", b"127", b"128", b"+255"):
			cases.apply(line(f, value), f, int(value))
		for bad in (b"\r1", b"\f1", b"\t-1", b"++3", b"+\t3", b"4294967295", b"+0256"):
			cases.apply(line(f, bad))
		for huge in (b"4294967296", b"9"*600):
			cases.apply(line(f, huge), error=34)
		return
	for text, pair in ((b"+1,-2", (1, -2)), (b"-0,+000", (0, 0)), (b"-123 \t, \t+045", (-123, 45)),
			(b"-2147483648,2147483647", (-2147483648, 2147483647)),
			(b"+2147483647,\t-2147483648", (2147483647, -2147483648))):
		cases.apply(line(f, text), f, pair)
	for bad in (b"", b"+", b"-", b"-+1", b"+ 2", b"-\t0", b"\r1", b"0xff", b"9.5", b"\v1", b"\f1"):
		cases.apply(line(f, bad+b",4"))
		cases.apply(line(f, b"3,"+bad))
	for huge in (b"2147483648", b"-2147483649", b"4294967296", b"8"*600):
		cases.apply(line(f, huge+b",1"), error=34)
		cases.apply(line(f, b"-4,"+huge), error=34)


def verify(sections, entries, directory=None):
	ignored, supplied = profile(directory)
	cases = Lines(sections, entries)
	# The earlier 111-field entry cannot accept a display field.
	for f in FIELDS:
		cases.apply(line(f, f.text(f.sample)))
	# Select the added mapping directly. Keep all other RAM bytes as guards.
	cases.pc = entry("openq5_apply_display_setting")
	for f in BOOT_FIELDS:
		cases.apply(b">"+f.key.encode()+b" 1\n")
	for raw in ignored:
		cases.apply(raw)
	groups = [(ignored, bytes(0x400))]
	if supplied:
		ui = bytearray(0x400)
		for f, raw in supplied.items():
			cases.apply(raw, f, f.profile)
			set_value(ui, f, f.profile)
		groups.append((list(supplied.values()), bytes(ui)))
	examples, guards, ui = [], [], bytearray(0x400)
	for f in FIELDS:
		limits(cases, f)
		for raw, expected in records(f):
			if expected is None:
				cases.apply(raw)
			else:
				cases.apply(raw, f, expected)
		examples.append(line(f, f.text(f.sample)))
		guards.append(line(f, f.text(f.profile)))
		guards.append(examples[-1])
		guards.append(line(f, f.text(f.profile)+b"mm"))
		set_value(ui, f, f.sample)
	groups.extend(((examples, ui), (ignored+guards+ignored, ui)))
	mixed = bytearray(ui)
	mixed[0x220] = 3
	mixed[0x27c:0x280] = pack("<f", 171.5)
	groups.append(([b">MIN_EXTRUDER_TEMP 171.5\n", *examples, b">DRIVE_SYSTEM 3\n"], mixed))
	cards = files(sections, entries, groups)
	values = {f.key: f.packed(f.sample) for f in FIELDS}
	starts = sum(live(sections, entries, fmt, examples, values) for fmt in boot.CARDS)
	if supplied:
		full = start_profile(sections, entries, read_config(directory), delta=True, writes=5)
		require(current(full) == {f.key: f.packed(f.profile) for f in FIELDS})
		require(full.m.read(UI+0x84, 1) == full.eeprom[0x608] == 3 and full.m.read(UI+0x1ed, 1) == 1)
		check_motion(full, (80, 80, 80, 367), 175)
		starts += 1
	return dict(fields=len(TABLE), supplied=len(supplied), ignored=len(ignored),
		rejected=cases.total-cases.accepted, accepted=cases.accepted, cards=cards, starts=starts)
