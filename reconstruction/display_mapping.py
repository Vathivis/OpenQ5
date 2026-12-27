"""Check the calibrated pointer from the 12-bit sensors through the event record."""
from itertools import product
from random import Random
from struct import pack

from display_samples import TICKS, CURRENT, LAST, SLEEP, point
from machine import require

CAL = 0x20002798
SENT = 0x2000ce20
PENDING, CHANGED, POSITION, HANDLER = 0x2000cdd8, 0x2000cde4, 0x2000cdf0, 0x2000ce44
BUFFER = 0x20004400


def records(pair):
	for down, diff in product((0, 1, 2, 255), range(-1, 12)):
		record = pack("<iiB3s", 181, 120, down, b"XYZ")
		old = bytearray(record)
		if diff >= 0:
			old[diff] ^= 0x81
		pair.write(BUFFER, record)
		for name in ("touch_store", "touch_change"):
			pair.write(PENDING, bytes(old))
			pair.write(CHANGED, bytes(old))
			pair.write(HANDLER, 0)
			pair.call(name, BUFFER)
			require(pair.original.read(HANDLER) == (0x08078eed if diff >= 0 or name == "touch_store" else 0))
			require(pair.call("touch_load", BUFFER+16, results=1) == bool(down))
			require(pair.original.read(BUFFER+16, 12) == int.from_bytes(record, "little"))
	for x, y in product((-1, 0, 1, 2, 3, 5, 319), (-2, -1, 0, 1, 2, 3, 240)):
		pair.write(SENT, bytes(8))
		pair.call("touch_move", x, y)
		require(pair.original.read(SENT, 8) == (0 if abs(x)+abs(y) < 3 else int.from_bytes(pack("<ii", x, y), "little")))
		pair.call("touch_position", x, y)
		require(pair.original.read(POSITION+8, 1) == (x >= 0 and y >= 0))


def mapping(pair):
	pair.write(TICKS, 17)
	pair.write(LAST+4, 17)
	for xs, ys in product(((100, 3100), (3100, 100), (100, 100)), ((400, 3400), (3400, 400), (400, 400))):
		pair.call("touch_calibrate", *xs, *ys)
		pair.write(CAL+16, bytes(32))
		for y, x in product((99, 100, 101, 1600, 3099, 3100, 3101), (399, 400, 401, 1900, 3399, 3400, 3401)):
			pair.write(CURRENT, pack("<HHB", x, y, 1))
			pair.call("touch_map")
		pair.write(CAL+16, 0x80000000)
		pair.call("touch_map")


def stroke(pair):
	pair.reset()
	pair.call("touch_calibrate", 100, 3100, 400, 3400)
	pair.write(CAL+40, b"\xff"*8)
	pair.write(SENT, b"\xff"*8)
	pair.write(SLEEP, 0, 1)
	pair.write(LAST, pack("<HHI", 1900, 1600, 0))
	for tick, (x, y, down) in enumerate(((1900, 1600, 0), (1900, 1600, 1),
			(1930, 1620, 1), (1970, 1660, 1), (0, 0, 0)), 1):
		pair.write(TICKS, tick*23)
		point(pair, x, y)
		pair.call("touch_map")
		require(pair.call("touch_load", BUFFER, results=1) == down)
		if tick == 2:
			require(pair.original.read(BUFFER) == 159 and pair.original.read(BUFFER+4) == 121)


def verify(pair):
	pair.reset(Random(0x2eaf8).randbytes(65536))
	records(pair)
	mapping(pair)
	stroke(pair)
