"""Compare menu scripts, five leveling positions and G333 command production."""
from itertools import permutations, product
from random import Random
from struct import pack

from machine import require
from transfer_buffer import UI
from transfer_receive import CONFIG
from transfer_serial import CONSOLE

CURSOR, PROBE_CURSOR, PROBE = 0x200025dc, 0x200028a0, 0x2000cd98
BUFFER, LINE, QUEUE = 0x20001974, 0x2000c964, 0x20004400
HEAD, TAIL = QUEUE+96, QUEUE+100
POINT, HOME = 0x20002300, 0x2000ce89


def queue(pair, start=0, busy=False):
	pair.write(CONSOLE+16, QUEUE)
	pair.write(QUEUE, b"!"*96+pack("<II", (start+busy) % 96, start))


def pending(m):
	head, tail = m.read(HEAD), m.read(TAIL)
	data = bytes(m.cpu.mem_read(QUEUE, 96))
	return (data+data)[tail:tail+(head-tail) % 96]


def scripts(pair):
	pair.reset()
	m = pair.original
	for name, slot in (("queue_script", CURSOR), ("g333_service", PROBE_CURSOR)):
		for n, start, busy in product((0, 1, 2, 3, 10, 79, 94, 95, 96, 99), (0, 1, 80, 95), (0, 1)):
			queue(pair, start, busy)
			pair.write(slot, BUFFER)
			pair.write(BUFFER, b"X"*n+b";next;\0")
			pair.write(LINE, b"!"*100)
			pair.call(name, CONSOLE)
			length = min(n, 95)
			line = b"X"*length+b"\n"
			require(m.read(slot) == BUFFER+(0 if busy else length+1))
			require(m.cpu.mem_read(LINE, 100) == line.ljust(100, b"\0"))
			require(pending(m) == (b"!" if busy else line[:95]))
		for text in (b"", b"G1\0G2;", b"G28;G1 X1;", b"M105\0"):
			queue(pair, 90)
			pair.write(slot, BUFFER)
			pair.write(BUFFER, text.ljust(200, b"\0"))
			pair.call(name, CONSOLE)
			expected = text.ljust(95, b"\0").split(b";", 1)[0][:95]
			require(pending(m) == ((expected+b"\n")[:95] if text else b""))
		pair.write(slot, BUFFER)
		pair.write(BUFFER, b"G28;G1 X2;M105;\0")
		for line in (b"G28\n", b"G1 X2\n", b"M105\n", b""):
			queue(pair, 95)
			pair.call(name, CONSOLE)
			require(pending(m) == line)


def levels(pair):
	pair.reset()
	m = pair.original
	positions = [(i*20-46, i*10+12) for i in range(5)]
	for i, (x, y) in enumerate(positions):
		pair.write(UI+0xc4+i*8, pack("<ii", x, y))
	for point, mode, home, busy, height in product((0, 1, 2, 3, 4, 5, 6, 255), (0, 3, 4),
			(0, 1, 2), (0, 1), (-32768, 0, 12, 32767)):
		queue(pair, 89, busy)
		pair.write(POINT, point, 1)
		pair.write(HOME, home, 1)
		pair.write(CONFIG+4, mode, 1)
		pair.write(UI+0x98, pack("<h", height))
		pair.call("queue_level_point", CONSOLE)
		first = point == home == 1
		require(not m.read(POINT, 1) and m.read(HOME, 1) == (0 if first else home))
		line = "!" if busy else ""
		if not busy and point in range(1, 6):
			x, y = positions[point-1]
			line = "G28\n" if first else ""
			line += f"G1 Z{height}\n" if mode == 3 else f"G91\nG1 Z{height}\nG90\n"
			line += f"G1 X{x} Y{y}\nG1 Z0\n"
		require(pending(m) == line.encode())


def probe_requests(pair):
	pair.reset()
	m = pair.original
	pair.write(PROBE_CURSOR, BUFFER)
	pair.write(BUFFER, b"M105;\0")
	for i in range(3):
		pair.write(UI+0x1f4+i*8, pack("<ii", i*10, -5-i))
	for active, point, request, apply, busy in product((0, 1, 2), (0, 1, 2, 3, 4, 255), (0, 1, 2), (0, 1, 2), (0, 1)):
		queue(pair, 92, busy)
		pair.write(PROBE_CURSOR, BUFFER)
		pair.write(PROBE+16, bytes([active, point, apply, request]))
		pair.call("g333_service", CONSOLE)
		result = b"!" if busy else b""
		if active == 1:
			if request == 1 and not busy and point in (1, 2, 3):
				i = point-1
				result = (b"G28\nG1 Z50\n" if i == 0 else b"")+f"G1 X{i*10} Y{-5-i}\nG30\n".encode()
				if i == 2:
					result += b"G28\n"
			require(m.read(PROBE+19, 1) == (0 if request == 1 else request))
			done = apply == 1 and not result
			require(m.read(PROBE+16, 1) == int(not done))
		elif not busy:
			result = b"M105\n"
		require(pending(m) == result)


def probe_result(pair, rng):
	m = pair.original

	def apply(data):
		queue(pair, 83)
		pair.write(PROBE, data+b"\x12\x34\x56\x78\x01\x03\x01\0")
		pair.call("g333_service", CONSOLE)
		require(not m.read(PROBE+16))
		return pending(m)

	for heights in (*permutations((-1, 0, 1)), (0, 0, 0), (0, 0, 1), (2, 1, 1), (3, 5, 5), (0, 700, 701)):
		answer = apply(pack("<fff", *heights))
		low = min(heights)
		if heights.count(low) != 1:
			require(not answer and m.read(PROBE+12) == 0x78563412)
			continue
		steps = [((x-low)*100) & 65535 for x in heights]
		line = "".join(f"M206 T1 P{893+2*i} S{n}\n" for i, n in enumerate(steps))
		require(answer == line.encode())
		require(m.cpu.mem_read(PROBE+12, 4) == pack("<HH", *(n for i, n in enumerate(steps) if heights[i] != low)))
	for words in product((0, 0x80000000, 1, 0xbf800000, 0x3f800000, 0x7f800000, 0xff800000, 0x7fc01234), repeat=3):
		apply(pack("<III", *words))
	for _ in range(512):
		apply(rng.randbytes(12))

	# A first call queues point 3. Complete the offset work only when the
	# simulated consumer has drained that command.
	queue(pair)
	pair.write(PROBE, pack("<fffI4B", 1, 0, 2, 0, 1, 3, 1, 1))
	pair.call("g333_service", CONSOLE)
	require(pending(m).endswith(b"G30\nG28\n") and m.read(PROBE+18, 1) == 1)
	pair.call("g333_service", CONSOLE)
	pair.write(TAIL, m.read(HEAD))
	pair.call("g333_service", CONSOLE)
	require(pending(m).startswith(b"M206 T1 P893 S100\n") and not m.read(PROBE+16))


def verify(pair):
	scripts(pair)
	levels(pair)
	probe_requests(pair)
	probe_result(pair, Random(0x2ce28))
