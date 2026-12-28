"""Compare the three inlined field decoders in q5_receive_commands."""
from contextlib import ExitStack
from itertools import product

import unicorn as uc

from command_input import as_float, capture, checksum
from machine import FLASH, require
from receiver import (ACTIVE, AUX, FILE, LAST, LENGTH, LINE, NUMBER, OFFSET, PENDING, QUEUE, RESENDS,
	RETRY, SERVICE, SLOT, TEXT, WAITS, receive, ring, seed, source)
from reports import BUFFERED


def decode(pair, data, expected, fields, extra=0):
	require(len(data) < 94)
	for port in ("primary", "auxiliary", "file"):
		m = pair.original
		if port == "file":
			source(pair, data+b"\n")
			require(not receive(pair) and m.read(FILE+OFFSET) == len(data)+1)
			require(m.read(LAST) == 0)
		else:
			aux = port == "auxiliary"
			seed(pair, aux=aux)
			ring(pair, data+b"\n", aux, 95)
			number = expected.get("N", 1234)
			require(receive(pair) == b"ok %d" % number+(b"\n" if aux else b"\r\n"), data)
			require(m.read(NUMBER) == number and m.read(LAST) == expected.get("N", 0))
			queue = AUX if aux else QUEUE
			require(m.read(queue+96) == m.read(queue+100))
		require(m.read(PENDING, 1) == 1 and not m.read(LENGTH, 1))
		require(m.read(TEXT, 1) == ("text" in expected))
		capture(m, SLOT)
		require(m.events[-1] == ("dispatch", fields, extra, int(port == "file"), expected),
			data, port, m.events[-1], expected)


def fields(pair):
	# A run of four spaces crosses the parser's unrolled whitespace test.
	for spaces in (0, 1, 4, 5, 9):
		gap = b" "*spaces
		for i, letter in enumerate(b"DCHABKLO"):
			value = -i-1
			data = b"G33 "+bytes([letter])+gap+b"%d" % value
			decode(pair, data, dict(G=33, argument=as_float(value)), 0x1004, 8 << i)
		for letter, value, flag, extra in (
				("X", -1.25, 8, 0), ("Y", 2.5, 16, 0), ("Z", 5.25, 32, 0), ("E", -3.5, 64, 0),
				("F", 1500, 256, 0), ("I", 1.125, 4096, 1), ("J", -4, 4096, 2), ("R", 9.5, 4096, 4)):
			data = b"g1 "+letter.lower().encode()+gap+str(value).encode()
			decode(pair, data, {"G": 1, letter: as_float(value)}, 4 | flag, extra)
		for letter, value, flag in (("T", 2, 512), ("S", -34, 1024), ("P", 78, 2048)):
			data = b"G90 "+letter.encode()+gap+str(value).encode()
			decode(pair, data, {"G": 90, letter: value & 0xffffffff}, 4 | flag)
		num = b"N"+gap+b"1 G"+gap+b"256"
		decode(pair, num+b"*"+gap+str(checksum(num)).encode(), dict(N=1, G=256), 0x1005)
		decode(pair, b"M"+gap+b"300", dict(M=300), 0x1002)
	decode(pair, b"G1 D8 C7 H6 A5 B4 K3 L2 O1", dict(G=1, argument=as_float(1)), 0x1004, 0x7f8)
	decode(pair, b"G1 X Y Z E F I J R", dict(G=1, X=0, Y=0, Z=0, E=0, F=0, I=0, J=0, R=0), 0x117c, 7)


def names(pair):
	for code, spaces, padding in product((20, 23, 28, 29, 30, 32, 36, 117), (1, 2, 3, 4, 5, 9), (0, 4)):
		prefix = b"M"+b"0"*padding+str(code).encode()+b" "*spaces
		for text in (b"", b"mixed Name.GCO*123"):
			want = text.partition(b"*")[0]
			if code not in (20, 117):
				want = want.partition(b" ")[0]
			decode(pair, prefix+text, dict(M=code, text=want), 0x8002)
	# Numeric parsing skips spaces. The separate filename scan starts at
	# the character immediately after M and therefore includes the digits.
	decode(pair, b"M 23 name.gco", dict(M=23, text=b"23"), 0x8002)


def incomplete(pair):
	for aux in (False, True):
		source(pair, b"M106 S45\n")
		if aux:
			pair.write(WAITS, 6, 1)
		ring(pair, b"M23 Job", aux)
		m = pair.original
		require(not receive(pair) and m.read(LENGTH, 1) == 7)
		require(not m.read(FILE+OFFSET) and not m.read(PENDING, 1) and m.read(FILE+ACTIVE, 1) == 1)
		require(m.cpu.mem_read(LINE, 7) == b"M23 Job")
		ring(pair, b".GCO\n", aux)
		receive(pair)
		require(m.string(m.read(SLOT+84)) == b"Job.GCO" and m.read(PENDING, 1) == 1)
		require(not m.read(FILE+OFFSET) and not m.read(SLOT+89, 1))
		pair.call("finish_command", SLOT)
		require(not receive(pair) and m.read(FILE+OFFSET) == 9)
		require(m.read(SLOT+89, 1) == 1 and m.read(SLOT+6, 2) == 106 and m.read(SLOT+32) == 45)


def discard_reply(pair):
	# A primary byte clears BUFFERED at 0x27a06. Normal serial_discard
	# never sets it. Exercise the other caller continuation only with
	# an explicitly changed RAM input. Neither instruction stream is skipped.
	def supply(u, pc, width, m):
		require(not m.read(BUFFERED, 1))
		m.write(BUFFERED, 1, 1)
		m.events.append(("supplied buffer mode",))

	entries = FLASH+pair.offsets["q5_serial_discard"], pair.entries["q5_serial_discard"]
	with ExitStack() as cleanup:
		for m, pc in zip(pair.machines, entries, strict=True):
			cleanup.callback(m.cpu.ctl_flush_tb)
			hook = m.cpu.hook_add(uc.UC_HOOK_CODE, supply, m, pc, pc)
			cleanup.callback(m.cpu.hook_del, hook)
			m.cpu.ctl_flush_tb()
		for oversized in (False, True):
			seed(pair, debug=0)
			if oversized:
				pair.write(LENGTH, 95, 1)
				pair.write(LINE, b"G1".ljust(95))
			ring(pair, b"0\n" if oversized else b"G1*0\n")
			m = pair.original
			require(receive(pair) == b"\nResend:1\nok\n")
			require(m.events.count(("supplied buffer mode",)) == 1 and m.read(BUFFERED, 1) == 1)
			require(not m.read(LENGTH, 1) and not m.read(PENDING, 1) and m.read(RESENDS, 1) == 14)
			require(m.read(QUEUE+96) == m.read(QUEUE+100))


def verify(pair):
	with pair.intercept("buffer_write", *SERVICE, *RETRY):
		fields(pair)
		names(pair)
		incomplete(pair)
		discard_reply(pair)
