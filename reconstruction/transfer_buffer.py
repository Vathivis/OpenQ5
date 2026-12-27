"""Compare transfer frames through the USART data and status registers."""
from itertools import product
from random import Random

from machine import require
from sd_scan import BUFFERED

BASE, PORT, UI, INPUT = 0x2000855c, 0x2000ba2c, 0x2000a22c, 0x20004400
FRAME, USED, USART = BASE+0x60c, BASE+0xb1c, 0x40013800


def frame(channel, payload):
	return bytes([0xa5, channel])+len(payload).to_bytes(2, "little")+payload+b"\xfc"


def serial_ready(pair, uart=USART):
	pair.write(PORT+20, uart)
	for m in pair.machines:
		m.banks[0x40000000][uart-0x40000000] = 0x80


def sent(m, uart=USART):
	return bytes(v for event, reg, width, v in m.events if event == "write" and reg == uart+4 and width == 2)


def request(pair, channel, data, expected, *, count=None, delayed=False):
	if data:
		pair.write(INPUT, data)
	if delayed and expected:
		pair.feed(USART, [0, 0x40, 0x80]+[0x80]*(len(expected)-1))
	pair.call("buffer_write", channel, INPUT if data else 0, len(data) if count is None else count)
	require(sent(pair.original) == expected)


def settings(pair, rng):
	for n, k, mode in product((0, 1, 2, 4, 20, 31), (0, 1, 2, 4, 35, 63), (0, 1, 2, 0x80, 0xff)):
		name = rng.randbytes(n).replace(b"\0", b"A")
		key = rng.randbytes(k).replace(b"\0", b"B")
		pair.write(UI+0x112, name+b"\0")
		pair.write(UI+0x132, key+b"\0")
		pair.write(UI+0x172, mode, 1)
		pair.write(USED, rng.randrange(252))
		payload = bytes([mode, n])+name+bytes([k])+key
		request(pair, 0, b"", frame(0, payload), count=0xffffffff, delayed=True)
		require(pair.original.read(USED) == 0 and not pair.original.read(FRAME, 256))

	for n, mode, port in product((0, 1, 4, 11, 64, 95), (0, 1, 2, 0xff), (0, 1, 443, 65535, 0x83a51234)):
		host = rng.randbytes(n).replace(b"\0", b"C")
		pair.write(UI+0x174, host+b"\0")
		pair.write(UI+0x173, mode, 1)
		pair.write(UI+0x1d4, port)
		pair.write(USED, rng.randrange(252))
		payload = bytes([10 if mode == 1 else 5, n])+host+(port & 65535).to_bytes(2, "little")
		request(pair, 4, b"", frame(4, payload), delayed=True)
		require(pair.original.read(USED) == 0 and not pair.original.read(FRAME, 256))

	for byte in range(256):
		pair.write(USED, byte)
		request(pair, 3, bytes([byte]), frame(3, bytes([byte])), count=byte, delayed=byte % 11 == 0)
		require(pair.original.read(USED) == 0 and not pair.original.read(FRAME, 256))
	for i, byte in enumerate((0xa5, 3, 1, 0, 0, 0)):
		pair.write(FRAME, b"\xff"*256)
		pair.call("buffer_write", 3, FRAME+i, 0)
		require(sent(pair.original) == frame(3, bytes([byte])))
	for count in (0, 1, 3, 5, 0x80000000, 0xffffffff):
		pair.write(USED, count)
		request(pair, 5, b"", frame(5, b""), count=count)
		require(pair.original.read(USED) == 0 and not pair.original.read(FRAME, 256))
	for channel in (1, 6, 7, 255, 256, 258, 259, 260, 261, 0xffffffff):
		data = rng.randbytes(256)
		pair.write(FRAME, data)
		pair.write(USED, 9)
		request(pair, channel, b"", b"", count=17)
		require(pair.original.read(USED) == 9 and pair.original.cpu.mem_read(FRAME, 256) == data)


def lines(pair, rng):
	def sequence(parts):
		pair.write(FRAME, bytes(256))
		pair.write(USED, 0)
		pending = b""
		for part in parts:
			expected = b""
			pending += part
			if len(pending) > 251:
				pending = b""
			elif pending.endswith(b"\n"):
				if not pending.startswith((b"wait", b"busy", b"X:")):
					expected = frame(2, pending)
				pending = b""
			request(pair, 2, part, expected)
			m = pair.original
			require(m.read(USED) == len(pending) and m.cpu.mem_read(FRAME+4, len(pending)) == pending)
			if not pending:
				require(not m.read(FRAME, 256))

	for text in (b"", b"\n", b"\r\n", b"\0\n", b"wait\n", b"wait here\n", b"waif\n", b"wat\n",
			b"busy\n", b"busy: test\n", b"bus\n", b"but\n", b"X:\n", b"X:0 Y:1\n", b"X\n",
			b"x:\n", b"Busy\n", b"ok\nok\n", b"ok\nwait", b"wait\nok\n", b"\xff\n"):
		for i in range(len(text)+1):
			sequence((text[:i], b"", text[i:], b"ok\n"))
	for n, k in product((0, 1, 4, 64, 247, 248, 249, 250, 251, 252), (0, 1, 2, 3, 4, 250, 251, 252)):
		sequence((b"a"*n, b"b"*k, b"\n", b"end\n"))
	for _ in range(60):
		sequence([rng.randbytes(rng.randrange(68))+rng.choice((b"", b"", b"\n")) for _ in range(8)])
	for count in (252, 256, 1024, 0x80000000, 0xffffffff):
		pair.write(USED, 0)
		pair.write(FRAME, b"\xff"*256)
		request(pair, 2, b"", b"", count=count)
		require(not pair.original.read(FRAME, 256))


def reports(pair):
	pair.write(BUFFERED, 1, 1)
	for text in (b"", b"ok", b"wait", b"busy: working", b"X:10", b"ok\n", b"e"*250, b"f"*251, b"g"*252):
		pair.write(INPUT, text+b"\0")
		pair.write(USED, 0)
		pair.write(FRAME, bytes(256))
		pair.call("output", INPUT)
		if text.startswith((b"wait", b"busy", b"X:")) or len(text) == 251:
			expected = b""
		elif len(text) > 251:
			expected = frame(2, b"\n")
		elif text.endswith(b"\n"):
			expected = frame(2, text)+frame(2, b"\n")
		else:
			expected = frame(2, text+b"\n")
		require(sent(pair.original) == expected)


def verify(pair):
	rng = Random(0x2ab90)
	pair.reset(rng.randbytes(65536))
	serial_ready(pair)
	settings(pair, rng)
	lines(pair, rng)
	reports(pair)
