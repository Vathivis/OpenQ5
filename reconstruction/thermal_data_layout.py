"""Audit the mapped data for other records with the same layout as the live tables."""
from struct import iter_unpack, unpack_from

from machine import FLASH, require

FIRST = 0x8000
PINS = 0x6f684
GLYPHS = PINS+89*24
CURVES = 0x70c1c
END = 0x71158
LENGTHS = (28, 21, 28, 20, 0, 0, 0, 34, 67, 20, 31, 31, 9, 46)


def scan_descriptors(raw):
	# Examine all byte alignments. Ignore the final three fields when
	# searching so an unfamiliar timer or ADC field cannot hide a hit.
	hits = []
	for at in range(FIRST, len(raw)-11):
		port, mask, clock = unpack_from("<III", raw, at)
		if not (0x40010800 <= port <= 0x40012000 and not port % 0x400):
			continue
		if 1 <= mask <= 0x8000 and mask.bit_count() == 1 and clock == 4 << ((port-0x40010800)//0x400):
			hits.append(at)
	require(hits == list(range(PINS, GLYPHS, 24)))
	require(unpack_from("<III", raw, GLYPHS) == (0, 0, 0x20202020))
	# Both glyph pointers select the first byte after the 89 records.
	font = unpack_from("<5I4BI", raw, 0x705d0)
	require(font[0] == FLASH+0x7282c+1 and font[5:9] == (8, 8, 1, 1))
	require(font[9] == FLASH+0x705bc)
	normal, overlay, extra, low, high, width, step, stride = unpack_from("<IIIHHBBBx", raw, font[9]-FLASH)
	require(normal == overlay == FLASH+GLYPHS and extra == FLASH+0x705b4)
	require((low, high, width, step, stride) == (32, 126, 6, 6, 1))
	return len(hits)


def declared(raw):
	pointers = unpack_from("<14I", raw, 0x30554)
	require(tuple(raw[0x3058c:0x3059a]) == LENGTHS)
	runs = []
	cursor = CURVES
	for kind, (count, address) in enumerate(zip(LENGTHS, pointers, strict=True), 1):
		if not count:
			require(address == 0 and kind in (5, 6, 7))
			continue
		require(address == FLASH+cursor)
		# Type 9 reserves 67 pairs but has a nine-pair zero suffix.
		used = 58 if kind == 9 else count
		end = cursor+4*used
		points = list(iter_unpack("<hh", raw[cursor:end]))
		require(all(0 <= sample <= 4096 and not temperature % 8 for sample, temperature in points))
		require(not any(raw[end:cursor+count*4]))
		runs.append((cursor, end, 1 if kind == 13 else -1))
		cursor += 4*count
	require(cursor == END and len(runs) == 11)
	return runs


def monotonic(raw):
	# Four possible byte alignments. The nine-point threshold is the
	# smallest populated row. No temperature bounds or scaling filter.
	for direction in (-1, 1):
		for alignment in range(4):
			begin = FIRST+alignment
			last = None
			for at in range(begin, len(raw)-3, 4):
				sample, temperature = unpack_from("<hh", raw, at)
				point = (sample, temperature*direction)
				if last is None or not (0 <= last[0] < point[0] <= 4096 and last[1] <= point[1]):
					if at-begin >= 36:
						yield begin, at, direction
					begin = at
				last = point
			if at+4-begin >= 36:
				yield begin, at+4, direction


def verify_layout(index, raw):
	pins = scan_descriptors(raw)
	rows = declared(raw)
	matches = set(monotonic(raw))
	require(set(rows) <= matches)
	extra = matches.difference(rows)
	# Eight overlapping runs of FAT character mappings. The first
	# halfword of the first run is the preceding zero alignment.
	fat = {entry for entry in extra if 0x29e86 <= entry[0] < entry[1] <= 0x2a248}
	require(len(fat) == 8 and all(direction == 1 for _, _, direction in fat))
	for start, end, _ in fat:
		points = list(iter_unpack("<hh", raw[start:end]))
		require(all(any(y % 8 for _, y in points[n:n+9]) for n in range(len(points)-8)))
	# Constant high halfwords of panel text pointers and DMA addresses.
	# Also inspect the one-byte offset that looks like a scaled curve.
	literals = {at: value for _, at, value in index["literals"]}
	aligned = ((0x40c94, 0x40cdc), (0x41220, 0x41244), (0x42da0, 0x42dd0))
	for start, end in (*aligned, (0x4d83c, 0x4d860)):
		for at in range(start, end, 4):
			require(literals[at] == unpack_from("<I", raw, at)[0])
	require(tuple(literals[at] for at in range(0x4d83c, 0x4d860, 4)) ==
		(0x40000400, 0x40000800, 0x40000c00, 0x40001000, 0x40001400,
			0x40013400, 0x40014000, 0x40014400, 0x40014800))
	require(any(block["start"] == 0x4d860 for block in index["blocks"]))
	# Four constant runs count twice because either direction is allowed.
	# The final decreasing run is within compressed startup data.
	constant = {(start, end, direction) for start, end in (*aligned, (0x70438, 0x70494))
		for direction in (-1, 1)}
	for start, end, _ in constant:
		require(len({y for x, y in iter_unpack("<hh", raw[start:end])}) == 1)
	require(extra == fat | constant | {(0x4d83d, 0x4d861, 1), (0x73208, 0x7322c, -1)})
	return dict(descriptors=pins, rows=len(rows), pairs=sum(LENGTHS), other_runs=len(extra))
