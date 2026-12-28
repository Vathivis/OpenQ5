"""Check panel format conversions and variadic inputs without retaining any stock strings."""
from contextlib import ExitStack
from itertools import product
import re
from struct import pack, unpack

from display_confirm import SERIAL
from display_filament_dialog_test import QUEUE, MODE, PARAMS
from display_font_profiles_linked import ProfileTables
from display_leveling import PAGE, UI
from display_network_linked import object_at
from display_print_test import PRINT
from display_panel_linked import Standalone, startup
from display_resource_index_linked import FORMATS, inventory
from machine import FLASH, SRAM, require


CONVERSION = re.compile(rb"%[0-9+ .#-]*[a-zA-Z%]")
OUTPUT, NAME = SRAM+0xd100, SRAM+0xd400


def samples():
	"""Generate short ASCII fixtures. The two queue records are for tests only."""
	data = {
		0x25884: b"%3d|%d", 0x2eab0: b"%3d|%d",
		0x26714: b"Bytes %d\nTime %d\nRate %d\n", 0x26748: b"%d %d/%d",
		0x2d580: b"M115\n;%d\n;%d\n", 0x2d594: b"M105\n;%d\n;%d\n",
		0x2ea94: b"%d%d:%d%d:%d%d @%0.2f", 0x42b88: b"A%d\nB%d\nC%d",
		0x48eec: b"%d %d/%d", 0x48ef8: b"B %d/%d", 0x4c47c: b"T%d",
		0x4d4f4: b"%d %d/%d", 0x51e6c: b"T%d", 0x51e70: b"Bed",
		0x51f3c: b"%d/%d", 0x52550: b"%d%%", 0x54474: b"%s",
		0x55c00: b"Height", 0x55c0c: b"%.2f", 0x5635c: b"P%0.2f",
	}
	for offset in (0x254c8, 0x2582c, 0x2e86c, 0x2e9e4):
		data[offset] = b"%3d"
	for i, axis in enumerate((b"X", b"Y", b"Z")):
		data[0x487dc+8*i] = axis+b" %0.2f"
	for offset in (0x4c484, 0x4c490, 0x4c49c):
		data[offset] = b"%d.%d"
	for offset in (0x4b958, 0x26ea0):
		data[offset] = b"T%d\nB%d"
		data[offset+16] = b"T%d\n"
		data[offset+24] = b"T%d\nF%d"
		data[offset+40] = b"\nF%d"
	for offset in (0x528cc, 0x52cb0):
		data[offset] = b"Fan"
		data[offset+4] = b"%d"
		data[offset+8] = b"0"
	require(data.keys() == FORMATS.keys() and len(data) == 44)
	return data


def audit(machine, data):
	# Examine grammar only. Never copy a vendor format into the C machine.
	for offset, sample in data.items():
		source = machine.string(FLASH+offset)
		require(len(sample) <= len(source), hex(offset))
		require(CONVERSION.findall(source) == CONVERSION.findall(sample), hex(offset))
		require(source.count(b"%") == sample.count(b"%"), hex(offset))
		require(source.count(b"\n") == sample.count(b"\n"), hex(offset))


def arguments(pair, offset, scenario):
	kinds = FORMATS[offset][0]
	words, values = [], []
	for i, kind in enumerate(kinds):
		if kind == "d":
			number = (0.0, -12.25, 209.75)[scenario]
			if len(words) & 1:
				words.append(0)
			words.extend(unpack("<II", pack("<d", number)))
			values.append(number)
		elif kind == "s":
			value = (b"", b"Panel 7", b"N"*100)[scenario]
			pair.write(NAME, value+b"\0")
			words.append(NAME)
			values.append(value)
		else:
			require(kind in ("i", "u"))
			if offset == 0x2ea94:
				value = ((0, 0, 0, 0, 0, 0), (1, 2, 3, 4, 5, 6), (6553, 5, 5, 9, 5, 9))[scenario][i]
			else:
				value = (0, 17+3*i, -1 if kind == "u" else -7-i)[scenario]
			# Some C callers pass unsigned words. The stock field is signed decimal.
			words.append(value & 0xffffffff)
			values.append(value)
	return words, tuple(values)


def verify_formats(pair, data):
	rows = inventory()["flash"]
	for offset, pattern in sorted(data.items()):
		capacity = rows[offset]["destination_bytes"]
		for scenario in range(3 if FORMATS[offset][0] else 1):
			words, values = arguments(pair, offset, scenario)
			expected = pattern % values
			require(len(expected) < capacity, hex(offset), len(expected), capacity)
			sentinel = b"\x9c"*(capacity+8)
			pair.write(OUTPUT-4, sentinel)
			size = pair.call("format", OUTPUT, FLASH+offset, *words, results=1)
			require(size == len(expected), hex(offset), scenario, size)
			memory = pair.rewrite.cpu.mem_read(OUTPUT-4, len(sentinel))
			require(memory == sentinel[:4]+expected+b"\0"+sentinel[5+size:], hex(offset), memory)


def verify_records(pair, data):
	pair.write(SERIAL+16, QUEUE)
	pair.write(UI+0xa0, pack("<4I", *PARAMS))
	for mode, head, pending in product((1, 2), (0, 76, 95), (False, True)):
		tail = (head-int(pending)) % 96
		body = bytearray(b"_"*96)
		pair.write(QUEUE, bytes(body)+pack("<II", head, tail))
		pair.write(MODE, mode, 1)
		pair.call("queue_filament", SERIAL)
		if not pending:
			pattern = data[0x2d580 if mode == 1 else 0x2d594]
			record = pattern % (PARAMS[mode+1], PARAMS[mode-1])
			for value in record:
				body[head] = value
				head = (head+1) % 96
		require(pair.rewrite.cpu.mem_read(QUEUE, 104) == bytes(body)+pack("<II", head, tail))


def verify_clock(pair):
	# Six integer digits precede the stack double. Check the actual caption
	# after formatting, including the second and hour rollover paths.
	m = pair.rewrite
	pair.call("desktop_init")
	pair.call("text_encoding_default")
	pair.write(NAME, b"Start\0")
	handle = pair.call("caption_create", 10, 73, 230, 21, 0, 2, 0, 352, NAME, results=1)
	require(handle)
	pair.write(PRINT+14, handle, 2)
	pair.write(PAGE, 3, 1)
	for hours, minutes, seconds, height, expected in (
		(0, 0, 1, 0.25, b"00:00:01 @0.25"),
		(12, 34, 56, -1.5, b"12:34:56 @-1.50"),
		(99, 59, 60, 127.75, b"100:00:00 @127.75"),
		(65535, 59, 59, 210.0, b"65535:59:59 @210.00"),
		(65535, 59, 60, 0.0, b"00:00:00 @0.00"),
	):
		pair.write(PRINT, pack("<HBB", hours, minutes, seconds))
		pair.write(PRINT+8, 255, 1)
		pair.write(0x20001ff8, pack("<f", height))
		pair.call("print_time_label")
		label = m.read(object_at(m, handle)+40, 2)
		require(m.string(object_at(m, label)) == expected, expected)


def exercise(pair):
	startup(pair)
	data = samples()
	if hasattr(pair, "original"):
		audit(pair.original, data)
	resources = ProfileTables(pair.rewrite, pair.entries)
	extra = {FLASH+offset: sample+b"\0" for offset, sample in data.items()}
	with ExitStack() as stack:
		for m in pair.machines:
			stack.enter_context(resources.attach(m, original=m is not pair.rewrite, extra=extra))
		verify_formats(pair, data)
		verify_records(pair, data)
		verify_clock(pair)


def self_test(sections, entries):
	pair = Standalone(sections, entries)
	exercise(pair)
	return pair.count


def verify(pair):
	pair.reset()
	exercise(pair)
