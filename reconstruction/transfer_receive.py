"""Exercise incoming channel framing and command responses through the USART."""
from itertools import product
from struct import pack

from machine import require
from sd_blocks import header
from sd_browser_start import mock_calls
from sd_files import FILE
from sd_names import NAME_SERVICES, conversion, short_entry
from sd_open import prepare
from transfer_buffer import BASE, FRAME, USED, INPUT, frame, serial_ready
from transfer_startup import ticks
from transfer_status import ADDRESS, STATE, status
from transfer_update import wire, JOB, LIMIT

RX_FRAME, RECEIVED = BASE+0x70c, BASE+0xb0e
LINES, READ, WRITE = BASE+0x2b4, BASE+0x314, BASE+0x318
PRINTING, CAPACITY, ELAPSED, CONFIG = 0x20009a24, 0x20002449, 0x2000c828, 0x2000a448
TOOL, BED, DUTY = 0x20001324, 0x200016cc, 0x2000ce08
IDLE = frame(2, b"M997 IDLE\n")


def receive(pair, data):
	require(len(data) <= 1024)
	if data:
		pair.write(INPUT, data)
	pair.call("transfer_receive", INPUT if data else 0, len(data), limit=3000000)
	return wire(pair.original)


def command(pair, text):
	return receive(pair, frame(1, text))


def boundaries(pair):
	m = pair.original
	for n in (0, 0x8000, 0xffff, 0x10000, 0xffffffff):
		pair.call("transfer_receive", 0, n)
	for i in range(8):
		data = b"!"*i+frame(1, b"M997\n")
		for split in range(len(data)+1):
			actual = receive(pair, data[:split])+receive(pair, data[split:])
			require(actual == IDLE and not m.read(RECEIVED, 2))
	for n in (*range(16), 511, 512, 1000, 1024):
		require(not receive(pair, b"z"*n) and not m.read(RECEIVED, 2))
	for n in (*range(12), 255, 511, 1019):
		data = frame(1, b"G"*n)
		for count in sorted({1, 2, 3, min(5, len(data)-1), max(1, len(data)//2)}):
			require(not receive(pair, data[:count]))
			require(m.read(RECEIVED, 2) == count, n, count, m.read(RECEIVED, 2))
			require(not receive(pair, data[count:]) and not m.read(RECEIVED, 2))
	for n in range(1, 12):
		cmd = frame(1, b"M997\n")
		require(receive(pair, cmd+b"?"*n) == IDLE)
		require(not m.read(RECEIVED, 2) and not m.read(RX_FRAME, 1024))
		# The second delimiter search leaves the gap in front of the header.
		require(receive(pair, cmd+b"?"*n+cmd) == IDLE)
		require(not m.read(RECEIVED, 2) and not m.read(RX_FRAME, 1024))
		require(receive(pair, cmd+cmd[:n % 10]) == IDLE)
		require(receive(pair, cmd[n % 10:]) == IDLE)
	require(receive(pair, frame(1, b"M997\n")*11) == IDLE*11)
	data = frame(1, b"G"*1019)
	for tail in (1, 4, 17, 1000):
		receive(pair, data[:-tail])
		require(receive(pair, data[-tail:]+frame(1, b"M997\n")) == IDLE)
	for bad in (frame(4, b"bad"), frame(255, b""), b"\xa5\x01\xff\xff\xfc", b"\xa5\x00\xfd\x03\xfc",
			b"\xa5"+bytes(1023), b"\xa5\x01\x03\0\xfc"+bytes(1019)):
		require(not receive(pair, bad))
		require(not m.read(RECEIVED, 2) and not m.read(RX_FRAME, 1024))
	for data in (b"\xa5\x01\x03\0\xfc", b"\xa5\x01\xfc\0", b"\xa5\x01\xfc\x03", b"\xa5\x01\x02\0"):
		require(not receive(pair, data) and m.read(RECEIVED, 2) == len(data))
		require(not receive(pair, bytes(1024-len(data))) and not m.read(RECEIVED, 2))
	require(not receive(pair, b"\xa5"+bytes(500)))
	require(not receive(pair, bytes(523)) and not m.read(RECEIVED, 2))

	info = frame(0, status(state=14, address=b"\x01\xfc\xa5\x04"))
	for i in range(len(info)+1):
		receive(pair, info[:i])
		receive(pair, info[i:]+frame(1, b"M997\n"))
		require(m.read(STATE, 1) == 20 and m.string(ADDRESS) == b"1.252.165.4")
	require(not receive(pair, frame(0, b"")))


def lines(pair):
	m = pair.original
	for text in (b"", b"\nM997\n", b"none\n", b"M997", b"m997\n", b"\0M997\n"):
		require(not command(pair, text))
	for text in (b"N4 M997\n", b"NM997\n", b"M997\r\n", b"GM997\n", b"xM9970\n",
			b"x"*100+b"\nM997\n", b"x"*95+b"M997\n"):
		require(command(pair, text) == IDLE)
	require(command(pair, b"M997\n\n\rM997\nM997") == IDLE*2)
	for text, limit, start, free in product((b"G28\n", b"N124 G1 X2\r\n", b"T0\n", b"N34 M555\n", b"G"*94+b"\n"),
			(5, 6, 255), (0, 1, 92, 95), (0, 2, 3, 4, 9, 12, 95)):
		pair.write(CAPACITY, limit, 1)
		pair.write(READ, (start+free+1) % 96)
		pair.write(WRITE, start)
		pair.write(LINES, b"!"*96)
		require(not command(pair, text))
		added = text if limit >= 6 and len(text) <= free else b""
		require(m.read(WRITE) == (start+len(added)) % 96)
		require(bytes(m.read(LINES+(start+i) % 96, 1) for i in range(len(added))) == added)


def reports(pair):
	for state in (0, 1, 2, 3, 255):
		pair.write(PRINTING, state, 1)
		status_line = {0: b"M997 IDLE\n", 1: b"M997 PRINTING\n", 2: b"M997 PAUSE\n"}.get(state)
		for prefix in (b"", b"ok", b"wait", b"busy", b"X:", b"wat", b"bush", b"a"*239, b"a"*241, b"a"*242):
			pair.write(USED, len(prefix))
			pair.write(FRAME+4, prefix)
			got = command(pair, b"M997\n")
			expected = b""
			if status_line and not prefix.startswith((b"wait", b"busy", b"X:")) and len(prefix+status_line) <= 251:
				expected = frame(2, prefix+status_line)
			require(got == expected)
		pair.write(USED, 0)
		pair.write(FILE+0x45c, 1234)
		pair.write(0x20002268, b"selected.gco\0")
		for size in (0, 1, 99, 100, 101, 102):
			pair.write(0x2000957c, b"x"*size+b"\0")
			require(command(pair, b"M994\n") == (frame(2, b"M994 selected.gco;1234\n")
				if state in (1, 2) and size <= 100 else b""))
		for hours, minutes, seconds in ((0, 0, 0), (12, 34, 56), (999, 255, -1), (12, 0, -128)):
			pair.write(ELAPSED, pack("<HBb", hours, minutes, seconds))
			line = f"M992 {hours}:{minutes}:{seconds}\n".encode()
			require(command(pair, b"M992\n") == (frame(2, line) if state in (1, 2) else b""))
	for size, pos in product((0, 1, 3, 1000, 0x80000000, 0xffffffff), (0, 1, 10, 123, 0x7fffffff, 0xffffffff)):
		pair.write(FILE+0x45c, pack("<II", size, pos))
		percent = (pos*100//size if size else pos*100) & 0xffffffff
		if percent >> 31:
			percent -= 1 << 32
		require(command(pair, b"M27\n") == frame(2, f"M27 {percent}\n".encode()))


def temperatures(pair):
	pair.write(DUTY, bytes(range(16)))
	pair.write(BED, 7, 1)
	pair.write(BED+8, pack("<ff", 44.75, 50.25))
	for i in range(3):
		tool = TOOL+i*0x9c
		pair.write(tool, i+1, 1)
		pair.write(tool+0x30, i+4, 1)
		pair.write(tool+0x38, pack("<ff", 201.75+i, 210.5+i))
	for tools, enabled, bed, override in product((-1, 0, 1, 2, 3), (0, 1), (0, 1, 2), (0xff, 9)):
		pair.write(CONFIG+0x74, bytes([tools & 255, bed]))
		pair.write(CONFIG+7, enabled, 1)
		pair.write(0x20001745, override, 1)
		pair.write(0x20001748, TOOL)
		text = ""
		if tools > 0:
			text = "T:201 /210"
			if enabled and bed == 1:
				pair.write(0x20001724+tools*4, BED)
				text += " B:44 /50 B@:7"
		text += f" @:{1 if override == 255 else override}"
		if tools >= 2:
			text += "".join(f" T{i}:{201+i} /{210+i} @{i}:{i+4}" for i in range(tools))
		require(command(pair, b"M991\n") == frame(2, (text+"\n").encode()))


def response_filters(pair):
	pair.write(PRINTING, 1, 1)
	pair.write(FILE+0x45c, pack("<II", 20, 7))
	pair.write(0x2000957c, b"1:/A.GCO\0")
	pair.write(0x20002268, b"A.GCO\0")
	pair.write(ELAPSED, pack("<HBb", 1, 2, 3))
	pair.write(CONFIG+0x74, b"\x01\0")
	pair.write(0x20001745, 9, 1)
	for query, line in ((b"M991", b"T:201 /210 @:9\n"), (b"M992", b"M992 1:2:3\n"),
			(b"M994", b"M994 A.GCO;20\n"), (b"M27", b"M27 35\n")):
		for prefix in (b"wait", b"busy", b"X:", b"wat", b"bush", b"waiT", b"busY", b"X!",
				b"a"*(251-len(line)), b"a"*(252-len(line))):
			pair.write(USED, len(prefix))
			pair.write(FRAME+4, prefix)
			skip = prefix.startswith((b"wait", b"busy", b"X:")) or len(prefix+line) > 251
			require(command(pair, query+b"\n") == (b"" if skip else frame(2, prefix+line)))
			require(pair.original.read(USED) == 0)


def controls(pair):
	screens = {"menu_clear": 0, "menu_01": 0}
	with pair.intercept(*NAME_SERVICES, *screens), ticks(pair):
		mock_calls(pair, screens, {})
		conversion(pair)
		for text, state in product((b"M26\n", b"M993\n", b"N2 M260\n"), range(4)):
			pair.write(PRINTING, state, 1)
			pair.write(0x20001ce0, b"1:/STOP.TXT\0")
			pair.write(0x200027e8, 0x90, 1)
			pair.write(ELAPSED+5, 1, 1)
			card = prepare(pair, header(), {74: short_entry(b"STOP    TXT", 0, 0).ljust(512, b"\0")})
			require(not command(pair, text))
			active = state in (1, 2)
			require(pair.original.read(0x200027e8, 1) == 0x90+4*active)
			require(pair.original.read(ELAPSED+5, 1) == int(not active))
			require((card[74][0] == 0xe5) == active)
		for text in (b"M995\n", b"M996\n"):
			pair.write(JOB, bytes(0x250))
			prepare(pair, header(), {74: bytes(512)})
			require(not command(pair, text) and pair.original.read(LIMIT) == 9)


def verify(pair):
	pair.reset()
	serial_ready(pair)
	boundaries(pair)
	lines(pair)
	reports(pair)
	temperatures(pair)
	response_filters(pair)
	controls(pair)
