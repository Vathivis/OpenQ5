"""Classify mapped F103 data by structure and references, without exporting payloads."""
from collections import Counter
import csv
from io import StringIO
from itertools import groupby
from pathlib import Path
from struct import calcsize, iter_unpack, unpack

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB, CS_MODE_MCLASS

from display_driver_test import TABLES
from display_qr_test import double
from display_resources_linked import parity_tables, selector
from machine import FLASH, require
from settings_catalog import embedded
from thermal_sensor_test import CURVES

REPORT = Path("docs/F103-data.csv")
OPEN = "Unclassified"


class DataMap:
	def __init__(self, machine, index):
		require(index["board"] == "F103" and index["base"] == FLASH)
		self.m = machine
		self.types = [None]*index["size"]
		for lo, hi, kind in index["ranges"]:
			if kind == "unknown":
				require(0x8000 <= lo < hi <= len(self.types))
				self.types[lo:hi] = [OPEN]*(hi-lo)
		self.unknown = index["coverage"]["unknown"]

	def read(self, offset, length):
		require(0x8000 <= offset < offset+length <= len(self.types), hex(offset), length)
		return bytes(self.m.cpu.mem_read(FLASH+offset, length))

	def mark(self, offset, length, kind):
		data = self.read(offset, length)
		previous = set(self.types[offset:offset+length])
		require(previous <= {OPEN, kind}, "Conflicting data roles", hex(offset), kind, previous)
		self.types[offset:offset+length] = [kind]*length
		return data

	def fields(self, offset, fmt, kind):
		return unpack(fmt, self.mark(offset, calcsize(fmt), kind))

	def report(self):
		stream = StringIO()
		writer = csv.writer(stream, lineterminator="\n")
		writer.writerow(("First file offset", "End (exclusive)", "Bytes", "Role"))
		totals = Counter()
		lo = 0
		for role, group in groupby(self.types):
			size = sum(1 for _ in group)
			if role:
				writer.writerow((f"0x{lo:05x}", f"0x{lo+size:05x}", size, role))
				totals[role] += size
			lo += size
		require(totals.total() == self.unknown)
		return stream.getvalue(), totals


def proportional(view, ptr, height, external):
	# A proportional font links ranges, with an eight-byte descriptor for
	# each glyph. The SPI font shares one descriptor across a whole range.
	seen = set()
	codes = set()
	while ptr:
		offset = ptr-FLASH
		require(offset not in seen, "Repeated font range", hex(offset))
		seen.add(offset)
		first, last, chars, ptr = view.fields(offset, "<HHII", "Font ranges")
		require(first <= last and codes.isdisjoint(range(first, last+1)))
		codes.update(range(first, last+1))
		for i in range(1 if external else last-first+1):
			width, step, stride, data = view.fields(chars-FLASH+8*i, "<BBBxI", "Glyph metrics")
			require(0 < width <= 8*stride and step)
			if external:
				require(data in (0, 0x600000))
				continue
			require(step == width)
			size = stride*height
			view.mark(data-FLASH, size, "Glyph bitmaps")
			if size % 4:
				require(not any(view.mark(data-FLASH+size, -size % 4, "Glyph alignment")))
	return len(seen), len(codes)


def fixed(view, ptr, height):
	primary, second, extra, low, high, width, step, stride = view.fields(
		ptr-FLASH, "<IIIHHBBBx", "Fixed font map")
	require(low <= high and 0 < width <= 8*stride and step)
	cell = height*stride
	view.mark(primary-FLASH, (high-low+1)*cell, "Glyph bitmaps")
	start, end, indices = view.fields(extra-FLASH, "<HHI", "Fixed font extension")
	require(start <= end)
	pairs = view.mark(indices-FLASH, (end-start+1)*4, "Fixed font overlay indices")
	ids = [value for value, in iter_unpack("<h", pairs)]
	require(min(ids) == -1 and max(ids) >= 0)
	view.mark(second-FLASH, (max(ids)+1)*cell, "Glyph bitmaps")
	return high-low+1+end-start+1


def fonts(view, offsets):
	counts = []
	for base, methods in TABLES.items():
		if not methods.startswith(("proportional_glyph", "fixed_glyph")):
			continue
		words = view.fields(base, "<5I4BI", "Font descriptor")
		require(words[:4] == tuple(FLASH+offsets["q5_"+name]+1 for name in methods.split()))
		require(words[5] == words[6] and words[7:9] == (1, 1))
		if methods.startswith("fixed_glyph"):
			require(fixed(view, words[9], words[5]) == 207)
		else:
			counts.append(proportional(view, words[9], words[5], base == 0x70bfc))
	require(sorted(counts) == [(2, 191), (33, 62), (127, 24162), (275, 1128)])


def panel(view, machine, entries):
	catalogs, generators = selector(machine, entries)
	labels = set().union(*(row.values() for row in catalogs.values()))
	require(len(labels) == 596)
	for address in sorted(labels):
		offset = address-FLASH
		length = view.read(offset, 512).index(0)+1
		view.mark(offset, length, "Panel text")
		if length % 4:
			require(not any(view.mark(offset+length, -length % 4, "Panel text alignment")))
	# Recompute the polynomial rows instead of using any table from the archive.
	rows = parity_tables(generators)
	require(len(rows) == 32)
	for address, expected in rows.items():
		size = (len(expected)+3) & ~3
		require(view.mark(address-FLASH, size, "QR parity generators") == expected.ljust(size, b"\0"))


def qr(view):
	# The original encoder scans a 74-byte record per QR version. Check
	# the identifying fields. Most of the layouts never reach the display.
	require(not any(view.mark(0x5cc48, 74, "QR layout sentinel")))
	for version in range(1, 41):
		data = view.mark(0x5cc48+version*74, 74, "QR layout records")
		number, words, low, medium, quartile, high = unpack("<6H", data[:12])
		require(number == version and words > low > medium > quartile > high > 0)
		area = (16*version+128)*version+64
		if version > 1:
			centers = version//7+2
			area -= (25*centers-10)*centers-55+36*(version >= 7)
		require(words == area//8)
	powers = view.mark(0x5c484, 256, "QR field tables")
	logs = view.mark(0x5c584, 256, "QR field tables")
	n = 1
	for i in range(255):
		require(powers[i] == n and logs[n] == i, i, n, powers[i], logs[n])
		n = double(n)


def pins(view):
	for pin in range(89):
		port, mask, clock, adc, timer, channel = view.fields(
			0x6f684+24*pin, "<6I", "GPIO descriptors")
		require(0x40010800 <= port <= 0x40012000 and not port % 1024)
		require(clock == 4 << ((port-0x40010800)//1024))
		require(mask.bit_count() == 1 and mask < 65536)


def sensors(view):
	# The two ADR instructions at 0x30386 and 0x3038a select the pointer
	# and length tables. Check the stored lengths, including unused rows.
	bases = view.fields(0x30554, "<14I", "Temperature curve pointers")
	sizes = view.fields(0x3058c, "<14B", "Temperature curve lengths")
	for kind, (base, count) in enumerate(zip(bases, sizes), 1):
		if kind not in CURVES:
			require(base == count == 0)
			continue
		require(base and count >= 2)
		data = view.mark(base-FLASH, 4*count, "Temperature curve points")
		points = list(iter_unpack("<hh", data))
		require(all(0 <= sample <= 4096 for sample, _ in points), kind)
		require(points[0][0] < points[1][0])


def callbacks(view, offsets):
	serial = (None, None, "serial_byte", None, "serial_available", "serial_read", None, "serial_discard", None)
	words = view.fields(0x72f18, "<9I", "Serial method table")
	require(words == tuple(FLASH+offsets["q5_"+name]+1 if name else 0 for name in serial))
	for start, methods in TABLES.items():
		if methods.startswith(("proportional_glyph", "fixed_glyph")):
			continue
		for i, name in enumerate(methods.split()):
			target, = view.fields(start+4*i, "<I", "Display callbacks")
			require(target == FLASH+offsets["q5_"+name]+1)


def startup(view, offsets):
	# Each branch displacement includes the Thumb bit and is relative to
	# its own word. No code from the third constructor is available here.
	for base, name in ((0x72f60, "clear_regions"), (0x72f70, "expand_regions"),
			(0x72f8c, "startup_constructors"), (0x730f0, "init_timer_objects"),
			(0x730f4, "init_motion_objects"), (0x730f8, None), (0x730fc, "serial_init")):
		kind = "Constructor list" if base >= 0x730f0 else "Startup region records"
		relative, = view.fields(base, "<I", kind)
		destination = (relative+base) & 0xffffffff
		if name:
			require(destination == offsets["q5_"+name]+1, hex(base))
		else:
			require(destination & 1 and 0x130 <= destination < 0x8000)
	clear = view.fields(0x72f64, "<3I", "Startup region records")
	require(clear == (0xa5d4, 0x200028b8, 0))
	data = view.fields(0x72f74, "<6I", "Startup region records")
	require(data == (2, 2, 0x731fc-0x72f7c, 534, 0x20000000, 10422))
	view.mark(0x72f7c+data[2], data[3], "Compressed startup data")


def settings(view, index):
	items = embedded(view.m, index)
	targets = {FLASH+offset for offset, _ in items.values()}
	for offset, marker in items.values():
		length = (len(marker)+4) & ~3
		require(view.mark(offset, length, "SD setting markers") == marker.ljust(length, b"\0"))
	for lo, hi, kind in index["ranges"]:
		if kind != "unknown" or not 0x8000 <= lo < 0x96b8:
			continue
		for pos in range((lo+3)&~3, min(hi, 0x96b8)-3, 4):
			pointer, = unpack("<I", view.read(pos, 4))
			if pointer in targets:
				view.mark(pos, 4, "SD marker pointers")
	for pos, path in ((0x6d55c, b"1:/robin_nano_config.txt"), (0x6d578, b"ROBIN_NANO_CONFIG.CUR")):
		size = (len(path)+4) & ~3
		require(view.mark(pos, size, "SD configuration paths") == path.ljust(size, b"\0"))


def references(view, index):
	"""Use literal pointers and PC-relative address calculations in known code."""
	addresses = {value-FLASH for _, _, value in index["literals"]}
	decoder = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
	for lo, hi, role in index["ranges"]:
		if role not in ("code", "fragment"):
			continue
		for pc, _, op, args in decoder.disasm_lite(view.read(lo, hi-lo), lo):
			if op == "adr" or ("pc, #" in args and op in ("add", "addw", "sub", "subw")):
				step = int(args.split("#")[1], 0)
				addresses.add(((pc+4)&~3) + (-step if op.startswith("sub") else step))
	for offset in sorted(addresses):
		if not 0x8000 <= offset < len(view.types) or view.types[offset] != OPEN:
			continue
		# Printable, terminated and padded is evidence for a string, not a
		# proof of what it means. Keep these out of the verified structures.
		text = view.read(offset, min(4096, len(view.types)-offset))
		next_zero = text.find(b"\0")
		if next_zero <= 0 or any(not (32 <= b < 127 or b in (9, 10, 13)) for b in text[:next_zero]):
			continue
		size = ((offset+next_zero+4)&~3)-offset
		if not any(text[next_zero:size]) and set(view.types[offset:offset+size]) == {OPEN}:
			view.mark(offset, size, "Referenced text candidate")


def verify(pair, index):
	view = DataMap(pair.original, index)
	fonts(view, pair.offsets)
	callbacks(view, pair.offsets)
	settings(view, index)
	panel(view, pair.rewrite, pair.entries)
	qr(view)
	pins(view)
	sensors(view)
	require(not any(view.mark(0x4e710, 2048, "Transfer buffer initializer")))
	# The two ADDW instructions in fat_upper index matching UTF-16 arrays.
	for offset in (0x29e88, 0x2a068):
		values = view.fields(offset, "<240H", "FAT uppercase tables")
		require(all(values[:-1]) and values[-1] == 0)
	startup(view, pair.offsets)
	references(view, index)
	return view.report()
