"""Trace card paths from the two serial ports to the command and record calls."""
from struct import unpack_from

from machine import require
from receiver import TICKS, TIME, WAITS
from sd_board_capture import FINISH, boot, compare, feed, line
from sd_command_service import CARD_COMMAND, SELECTED
from sd_main_loop import WRITING
from sd_record_service import MAIN_RECORD
from sd_scan import BUFFERED
from transfer_buffer import USART, frame
from transfer_packet import HEAD, TAIL
from transfer_poll import MODE
from transfer_receive import LINES, READ, RECEIVED, WRITE
from transfer_update import wire


def primary(boards):
	m = boards[0].m
	for code in (23, 28, 30, 32):
		cmd = b"M%d " % code
		prefix = b"1:/" if code == 23 else b""
		for raw, start, name in (
				(b"Models/PaRt.GCO", cmd, b"Models/PaRt.GCO"),
				(b"  /a b.gco", cmd+b"  ", b"/a"),
				(b"\tA\\B*987", cmd, b"\tA\\B"),
				(b"", cmd, b""),
				(b"1:/A.GCO", cmd, b"1")):
			selected = m.string(SELECTED)
			path = prefix+name
			split = b":" in raw
			_, echo = line(boards, cmd+raw+b"\n", start+path, 0x8002, path,
				command=True, left=7 if split else 0)
			require(echo == b"Echo:"+cmd+path+b"\r\n")
			require(m.string(SELECTED) == (path if code == 23 else selected))
			if split:
				# The remaining file extension contains a G and parses as G0.
				samples, uart = feed(boards, b"")
				require([s.where for s in samples] == ([MAIN_RECORD, FINISH] if code == 28 else [FINISH]))
				s = samples[0]
				require(s.line == b"/A.GCO" and s.fields & 4 and unpack_from("<H", s.slot, 8)[0] == 0)
				require(uart.endswith(b"Echo:G0 \r\n"*(1+(code == 28))))
			if code == 28:
				for other in (b"M30 old.gco", b"M32 new.gco"):
					line(boards, other+b"\n", other, 0x8002, other[4:])
				line(boards, b"M29\n", b"M29", 0x8002, b"", end=True)
	require(len(boards[0].requests) == 20 and not m.read(WAITS, 1))


def post(boards, payload, expected):
	data = frame(1, payload)
	m = boards[0].m
	start = m.read(READ)
	require(m.read(WRITE) == start and m.read(MODE, 1) == 1)
	for b in boards:
		b.m.events.clear()
		tail = b.m.read(TAIL)
		require(tail == b.m.read(HEAD))
		for byte in data:
			b.m.write(USART, 0xa0, 2)
			b.m.write(USART+4, byte, 2)
			b.interrupt("usart1_irq")
		b.m.write(USART, 0x80, 2)
		require(b.m.read(HEAD) == (tail+len(data)) % 1024 and b.m.read(TAIL) == tail)
	compare(boards, "aux IRQ")
	# The transfer poll runs after the receiver. It queues but does not publish.
	samples, uart = feed(boards, b"")
	require(not samples and not uart and not wire(m))
	require(m.read(HEAD) == m.read(TAIL) and not m.read(RECEIVED, 2))
	require(m.read(READ) == start and m.read(WRITE) == (start+len(expected)) % 96)
	require(bytes(m.read(LINES+(start+i) % 96, 1) for i in range(len(expected))) == expected)


def idle(boards, deferred=False):
	m = boards[0].m
	for n in range(1, 7):
		for b in boards:
			b.m.events.clear()
			for _ in range(1001):
				b.interrupt("systick_irq")
		compare(boards, n)
		require(m.read(TICKS)-m.read(TIME) == 1001)
		samples, uart = feed(boards, b"")
		require(uart == b"wait\r\n")
		require(m.read(WAITS, 1) == n and m.read(BUFFERED, 1) == (n == 6))
		if deferred and n == 6:
			require([s.where for s in samples] == [CARD_COMMAND, FINISH])
			require(samples[0].line == b"M30 1:/DEFER.GCO")
			require(wire(m) == frame(2, b"ok 2\n")+frame(2, b"Echo:M30 1:/DEFER.GCO\n"))
		else:
			require(not samples and not wire(m))
		if n == 5 and not deferred:
			post(boards, b"M30 1:/TOOEARLY.GCO\n", b"")


def auxiliary(boards, rows):
	payload = b"".join(row[0]+b"\n" for row in rows)
	require(len(payload) < 96)
	post(boards, payload, payload)
	b = boards[0]
	m = b.m
	for raw, code, name, number in rows:
		start = m.read(READ)
		selected = m.string(SELECTED)
		writing = m.read(WRITING, 1)
		calls = len(b.requests)
		samples, uart = feed(boards, b"")
		require(m.read(READ) == (start+len(raw)+1) % 96 and not uart and len(samples) == 2)
		s, finish = samples
		require(s.where == (MAIN_RECORD if writing else CARD_COMMAND) and finish.where == FINISH)
		require(s.text == name and s.fields == 0x8002+bool(number) and s.number == s.last == number)
		require(s.buffer == finish.buffer and s.slot == finish.slot and unpack_from("<H", s.slot, 6)[0] == code)
		prefix = b"N%d M%d " % (number, code) if number else raw.split(b" ", 1)[0]+b" "
		require(s.line == prefix+name)
		if writing:
			require(len(b.requests) == calls and b.records[-1] == (code == 29))
		else:
			require(b.requests[calls:] == [(code, name)])
		require(m.string(SELECTED) == (name if code == 23 and not writing else selected))
		require(m.read(WRITING, 1) == ((writing or code == 28) and code != 29))
		ack = frame(2, b"ok %d\n" % number)
		echo = (b"N%d " % number if number else b"")+b"M%d " % code+name
		require(wire(m) == ack+frame(2, b"Echo:"+echo+b"\n")*(1+writing))
	require(m.read(READ) == m.read(WRITE))


def priority(boards):
	b = boards[0]
	m = b.m
	aux = b"M30 1:/DEFER.GCO\n"
	post(boards, aux, aux)
	start = m.read(READ)
	line(boards, b"M32 LOCAL.GCO\n", b"M32 LOCAL.GCO", 0x8002, b"LOCAL.GCO", command=True)
	require(not m.read(WAITS, 1) and not m.read(BUFFERED, 1) and m.read(READ) == start)
	calls = len(b.requests)
	idle(boards, deferred=True)
	require(b.requests[calls:] == [(30, b"1:/DEFER.GCO")] and m.read(READ) == m.read(WRITE))


def exercise(boards):
	b = boards[-1]
	primary(boards)
	idle(boards)
	# The auxiliary packet filter looks for an uppercase G, M or T anywhere.
	post(boards, b"m30 test.gco\n", b"")
	auxiliary(boards, (
		(b"M23 1:/PRINT.GCO", 23, b"1:/PRINT.GCO", 0),
		(b"M23 0:/PRINT.GCO", 23, b"1:/0:/PRINT.GCO", 0),
		(b"M23 xx1:/tt.gco", 23, b"xx1:/tt.gco", 0),
		(b"m32 test.GCO", 32, b"test.GCO", 0)))
	auxiliary(boards, (
		(b"M28 1:/a.GCO", 28, b"1:/a.GCO", 0),
		(b"M30 1:/b.GCO", 30, b"1:/b.GCO", 0),
		(b"M32 1:/c.GCO", 32, b"1:/c.GCO", 0),
		(b"M29 ", 29, b"", 0)))
	auxiliary(boards, (
		(b"M30 0:/Dir/File.GCO", 30, b"0:/Dir/File.GCO", 0),
		(b"M32 1:/B Test.GCO", 32, b"1:/B", 0),
		(b"M30 1:/X*87", 30, b"1:/X", 0),
		(b"M32 1:/Y;comm", 32, b"1:/Y", 0)))
	auxiliary(boards, (
		(b"N1 M30 1:/Z*23", 30, b"1:/Z", 1),
		(b"N2 M32 1:/f.GCO*0", 32, b"1:/f.GCO", 2)))
	priority(boards)
	line(boards, b"M30 local.gco\n", b"M30 local.gco", 0x8002, b"local.gco", command=True)
	require(not b.m.read(WAITS, 1) and not b.m.read(BUFFERED, 1))
	post(boards, b"M32 1:/LATE.GCO\n", b"")
	return dict(resets=1, commands=b.visits["q5_finish_command"], polls=len(b.stages)-4, serial_bytes=b.interrupts["usart3_irq"],
		aux_bytes=b.interrupts["usart1_irq"], waits=12, requests=len(b.requests), records=len(b.records))


def verify(sections, entries, raw=None, offsets=None):
	return exercise(boot(sections, entries, raw, offsets))
