"""Feed touch SPI2 at register level. Compare each bus operation and output word."""
from itertools import permutations, product
from random import Random
from struct import pack

from machine import require

SPI = 0x40003800
SR, DR = SPI+8, SPI+12
LAST, TICKS, CURRENT = 0x2000ce28, 0x2000ce74, 0x2000cdfc
WAKE, IDLE, SLEEP = 0x2000ce88, 0x2000cbd4, 0x2000cbad
OUT = 0x20007000


def feed_samples(pair, xs, ys):
	replies = []
	for y, x in zip(ys, xs, strict=True):
		for value in (y, x):
			word = 0x8005 | (value << 3)
			replies.extend((0xe1, word >> 8, word & 255))
	pair.feed(SR, [2, 1]*len(replies))
	pair.feed(DR, replies)


def point(pair, x, y):
	feed_samples(pair, [x]*4, [y]*4)


def transfers(pair):
	for value, divider in product((0, 0xffff, 0x438), (0, 8, 0x28, 0x38, 0xf0)):
		pair.write(SPI, value, 2)
		pair.call("touch_rate", divider)
	for word in (0, 1, 7, 8, 0x1234, 0x7fff, 0x8000, 0xffff):
		for delay in (0, 1, 500):
			pair.feed(SR, ([0]*delay+[2]+[0]*delay+[1])*2)
			pair.feed(DR, [word >> 8, word & 255])
			require(pair.call("touch_sample", results=1) == (word >> 3 & 4095))
	for first, second in product(([0]*501, [2]+[0]*501, [2, 1]), repeat=2):
		pair.feed(SR, first+second)
		pair.feed(DR, [0x33 for seq in (first, second) if seq[-1] == 1])
		pair.call("touch_sample", results=1)


def filtering(pair):
	vectors = [(0, 0, 0, 0), (4095,)*4, (1, 300, 351, 4095), (0, 19, 20, 200)]
	vectors.extend(permutations((0, 1500, 1550, 4095)))
	for m in pair.machines:
		m.touch_hook = m.trace_writes(OUT, 4)
	try:
		for xs, ys in product(vectors, vectors[:5]):
			feed_samples(pair, xs, ys)
			pair.call("touch_filter", OUT, OUT+2)
			lo, hi = sorted(xs)[1:3]
			a, b = sorted(ys)[1:3]
			good = hi-lo <= 50 and b-a <= 50
			expected = (lo+hi)//2 | ((a+b)//2 << 16) if good else 0
			require(pair.original.read(OUT) == expected)
			writes = [v for op, address, size, v in pair.original.events if op == "write" and address == DR]
			require(writes == [0x90, 0, 0, 0xd0, 0, 0]*4)
	finally:
		for m in pair.machines:
			m.cpu.hook_del(m.touch_hook)
			del m.touch_hook


def polling(pair):
	for status in (0, 1, 2, 127, 128, 255):
		pair.write(CURRENT+4, status, 1)
		pair.call("touch_status", results=1)
		pair.call("touch_y", results=1)
	for last, now, read in ((100, 100, False), (10, 30, False), (10, 31, True),
			(0xfffffff0, 5, False), (0xfffffff0, 6, True)):
		pair.write(TICKS, now)
		pair.write(LAST, pack("<HHI", 1200, 900, last))
		pair.write(SLEEP, 0, 1)
		if read:
			point(pair, 1200, 900)
		pair.call("touch_poll", OUT)
		require(bool(pair.original.events) == read)
	for (x, y), delta, sleep in product(((10, 80), (11, 4084), (4084, 11), (4085, 400),
			(700, 10), (900, 4085), (1900, 2000)), (-51, -50, 0, 49, 50, 51), (0, 1, 2)):
		for name, args in (("touch_poll", (OUT,)), ("touch_x", ()), ("touch_read", (OUT, OUT+2))):
			pair.write(TICKS, 125)
			pair.write(LAST, pack("<hhI", x+delta, y-delta, 100))
			pair.write(SLEEP, sleep, 1)
			pair.write(WAKE, 0, 1)
			pair.write(IDLE, 0x10000)
			pair.write(CURRENT, pack("<HHB", 71, 72, 0))
			point(pair, x, y)
			pair.call(name, *args, results=int(name != "touch_poll"))
			valid = 11 <= x <= 4084 and 11 <= y <= 4084
			require(pair.original.read(WAKE, 1) == (valid and sleep == 1))
			require(pair.original.read(LAST+4) == (125 if valid and sleep != 1 and abs(delta) <= 50 else 100))
			if name == "touch_read" and not valid:
				require(pair.original.read(OUT) == 0)


def verify(pair):
	pair.reset(Random(0x5f21c).randbytes(65536))
	transfers(pair)
	filtering(pair)
	polling(pair)
