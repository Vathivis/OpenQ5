"""Compare both receive rings, line numbers and SD input against the original receiver."""
from itertools import product
from random import Random
from struct import pack

from command_input import checksum
from machine import require
import reports
from sd_browser_page import stop_at_request
from sd_files import FILE, POSITION
from sd_media import Session, direct
from sd_open import opened, close
from sd_position import OFFSET, ACTIVE, RECORD, CONFIG
from sd_reads import BUF
from sd_scan import DEBUG, HEAD, PENDING, LINE, SLOT
from uart import QUEUE

AUX = 0x20008810
TICKS = 0x2000ce74
LAST, NUMBER, TIME, FATAL = HEAD+0x6c, HEAD+0x70, HEAD+0x74, HEAD+0x78
LENGTH, COMMENT, TEXT, RESENDS, ERRORS, WAITS = (HEAD+i for i in (2, 3, 5, 6, 8, 9))
SIZE = FILE + 0x45c
SERVICE = ("nv_write", "fat_unlink", "idle_service", "touch_map", "gui_pump", "poll_ui_event")
RETRY = ("file_read", "file_close", "sd_init", "volume_register", "file_open", "file_seek")


def seed(pair, *, aux=False, age=0, last=0, budget=255, debug=4):
	pair.reset()
	reports.configure(pair, False)
	pair.write(TICKS, 17)
	pair.write(TIME, (17-age) & 0xffffffff)
	pair.write(LAST, last)
	pair.write(NUMBER, 1234)
	pair.write(RESENDS, budget, 1)
	pair.write(WAITS, 6 if aux else 0, 1)
	pair.write(DEBUG, debug, 1)
	pair.write(SLOT, bytes([0x6d])*92)


def ring(pair, data, aux=False, start=89):
	require(len(data) < 96)
	end = (start+len(data)) % 96
	address = AUX if aux else QUEUE
	for i, byte in enumerate(data):
		pair.write(address+(start+i) % 96, byte, 1)
	indices = (start, end) if aux else (end, start)
	pair.write(address+96, pack("<II", *indices))


def receive(pair):
	pair.call("receive_commands", limit=2000000)
	return reports.output(pair.original)


def serial(pair):
	m = pair.original
	for aux in (False, True):
		end = b"\n" if aux else b"\r\n"
		seed(pair, aux=aux)
		ring(pair, b"\0\n\rG1 X-3.25 Y4;ignore:\nM105\r", aux)
		require(receive(pair) == b"ok 1234"+end)
		require(m.read(PENDING, 1) == 1 and m.read(SLOT+8, 2) == 1)
		require(not m.read(SLOT+89, 1))
		pair.write(TEXT, 1, 1)
		require(not receive(pair) and m.read(TEXT, 1) == 1)
		pair.call("finish_command", SLOT)
		require(receive(pair) == b"ok 1234"+end and m.read(SLOT+6, 2) == 105)
		seed(pair, aux=aux)
		ring(pair, b"M117 ready:next\n", aux)
		receive(pair)
		require(m.string(m.read(SLOT+84)) == (b"ready:next" if aux else b"ready"))
		seed(pair, aux=aux)
		ring(pair, b"G1 X2", aux)
		require(not receive(pair) and m.read(LENGTH, 1) == 5)
		ring(pair, b".25\n", aux)
		require(receive(pair) == b"ok 1234"+end and m.read(SLOT+12) == 0x40100000)
		seed(pair, aux=aux)
		ring(pair, b"N9001 M110\n", aux)
		require(receive(pair) == b"ok"+end and m.read(LAST) == 9001 and not m.read(PENDING, 1))
		for code in (112, 999, 105):
			for fault in (False, True):
				seed(pair, aux=aux)
				if fault:
					pair.write(FATAL, 0x20004000)
					pair.write(0x20004000, b"example\0")
				ring(pair, b"M"+str(code).encode()+b"\n", aux)
				msg = receive(pair)
				blocked = fault and code != 999
				require((b"fatal:example" in msg) == blocked)
				require(bool(m.read(PENDING, 1)) != blocked)
		for count in (0, 1, 2, 3, 255):
			seed(pair, aux=aux)
			pair.write(ERRORS, count, 1)
			ring(pair, b"X4\n", aux)
			require(receive(pair).startswith(b"Error:Format error"))
			require(m.read(PENDING, 1) == int(2 <= count < 255))
		for complete in (False, True):
			seed(pair, aux=aux)
			pair.write(LENGTH, 95, 1)
			pair.write(LINE, b"G1"+b" "*93)
			ring(pair, b"\n" if complete else b"0", aux)
			out = receive(pair)
			if complete:
				require(m.read(PENDING, 1) == 1)
			elif aux:
				require(m.read(LENGTH, 1) == 96)
			else:
				require(out == b"\r\nResend:1\r\nok\r\n")


def numbers(pair):
	for aux, last, step, budget, debug in product((False, True), (0, 90, 65535, 0xffffffff),
			(-40, -39, 0, 1, 2, 65537), (0, 1, 14, 255), (0, 4)):
		seed(pair, aux=aux, last=last, budget=budget, debug=debug)
		number = (last+step) & 0xffffffff
		line = b"N"+str(number).encode()+b" G90"
		ring(pair, line+b"*"+str(checksum(line)).encode()+b"\n", aux)
		out = receive(pair)
		# The signed decimal reader saturates before the 16-bit sequence test.
		parsed = min(0x7fffffff, number)
		require(pair.original.read(NUMBER) == parsed)
		if ((parsed-last) & 0xffff) == 1:
			require(pair.original.read(PENDING, 1) == 1 and pair.original.read(LAST) == parsed)
		elif ((last-parsed) & 0xffff) >= 40 and budget == 255:
			require(b"Resend:" in out and pair.original.read(RESENDS, 1) == 14)
		else:
			require(out.startswith(b"skip "))
	for aux, debug in product((False, True), (0, 4)):
		seed(pair, aux=aux, debug=debug)
		ring(pair, b"N1 G90*0\n", aux)
		out = receive(pair)
		require(b"Resend:1" in out and (b"Wrong checksum" in out) == bool(debug))


def timing(pair):
	for age, length, budget, waits, buffered in product((0, 200, 201, 1000, 1001, 0xffffffff),
			(0, 3), (0, 14, 128, 255), (0, 5, 6, 7), (0, 1)):
		seed(pair, age=age, budget=budget)
		pair.write(LENGTH, length, 1)
		pair.write(WAITS, waits, 1)
		pair.write(reports.BUFFERED, buffered, 1)
		out = receive(pair)
		resend = (budget < 128 or length) and age > 200
		require((b"Resend:" in out) == bool(resend))
		require((b"wait" in out) == (not resend and age > 1000))
	for waits, active in product((0, 5, 6), (0, 1, 2, 99, 100, 255)):
		seed(pair, age=1001)
		pair.write(FILE+ACTIVE, active, 1)
		pair.write(WAITS, waits, 1)
		ring(pair, b"M105\n")
		ring(pair, b"M114\n", True)
		receive(pair)
		require(pair.original.read(SLOT+6, 2) == 105)
		require(not pair.original.read(WAITS, 1))


def services(pair):
	def save(m, offset, src, count, _):
		require(offset == 0x44c and count == 1)
		m.events.append(("save", offset, m.read(src, count)))

	def unlink(m, path, *_):
		require(path == 0x20001ce0)
		m.events.append(("unlink", m.string(path)))
		return 0

	pair.mock("nv_write", save)
	pair.mock("fat_unlink", unlink)
	for label in SERVICE[2:]:
		pair.mock(label, lambda m, *_, name=label: m.events.append((name,)) or 0)


def source(pair, data, mode=1, retry=None):
	seed(pair)
	services(pair)
	pair.write(FILE+ACTIVE, mode, 1)
	pair.write(SIZE, len(data))
	positions = dict.fromkeys(pair.machines, 0)
	failed = dict.fromkeys(pair.machines, False)

	def read(m, file, dst, count, done):
		i = positions[m]
		require(file == FILE and count == 1 and i < len(data))
		m.events.append(("read", i))
		if i == 2 and (not failed[m] or retry == "twice") and retry:
			failed[m] = True
			m.write(done, 0)
			if retry == "cancel":
				m.write(FILE+ACTIVE, 0, 1)
			return 1
		m.write(dst, data[i], 1)
		m.write(done, 1)
		positions[m] = i+1
		if retry == "late" and failed[m]:
			m.write(FILE+ACTIVE, 0, 1)
		return 0

	def seek(m, file, offset, *_):
		require(file == FILE)
		m.events.append(("seek", offset))
		positions[m] = offset
		return 0

	def reopen(m, file, path, flags, _):
		require(file == FILE and path == 0x20002268 and flags == 1)
		m.events.append(("open",))
		return int(retry == "open")

	pair.mock("file_read", read)
	pair.mock("file_open", reopen)
	pair.mock("file_seek", seek)
	for label in ("file_close", "sd_init", "volume_register"):
		pair.mock(label, lambda m, *_, name=label: m.events.append((name,)) or 0)


def files(pair):
	m = pair.original
	for mode, text in product((0, 1, 2, 3, 99, 100, 255), (b"", b"\n", b"\r\n;ignore\nG28\n",
			b";comment:G90\nM105\r", b"M117 ready:rest", b"G1 X2.5", b"N42 M110\n", b"G1*0\n",
			b"X1\n", b"\0G1\0Y2\r", b"G", b"G1"+b" "*93+b"G90\n", b"G1;ignored")):
		source(pair, text, mode)
		receive(pair)
		if mode in (0, 100, 255):
			require(not m.events)
		if m.read(PENDING, 1):
			require(m.read(SLOT+89, 1) == 1)
		if mode == 2:
			require(m.read(FILE+ACTIVE, 1) == 0)
	for active, led, event, aux in product((1, 2), (0, 1, 2), (0, 1, 2), (False, True)):
		source(pair, b"", active)
		pair.write(WAITS, 6 if aux else 0, 1)
		pair.write(CONFIG+0xf8, led, 1)
		pair.write(0x2000a404, event, 1)
		pair.write(0x20009a24, 0xee, 1)
		pair.write(0x20001ce0, b"1:/resume\0")
		end = b"\n" if aux else b"\r\n"
		require(receive(pair) == b"Done printing file"+end+b"mks Done"+end)
		require(("save", 0x44c, 0xa9) in m.events and m.read(RECORD, 1) == 0xa9)
		require(("unlink", b"1:/resume") in m.events and not m.read(0x20009a24, 1))
		require(m.read(CONFIG+0xf8, 1) == (0 if led == 1 else led))
		require(m.read(0x2000a404, 1) == (0 if event == 1 else event))
	source(pair, b"\xffG90\n", retry="open")
	with stop_at_request(pair, (0x28ed2,), saved=7, frame=48) as stops:
		receive(pair)
		require(stops == [0x28ed2] and ("open",) in m.events)
	for retry in ("once", "cancel", "late", "twice", "open"):
		source(pair, b"G1 X2.5\nM105\n", retry=retry)
		with stop_at_request(pair, (0x28ed2,), saved=7, frame=48) as stops:
			receive(pair)
			if retry in ("twice", "open"):
				require(stops == [0x28ed2] and m.events[-4:] == [(name,) for name in SERVICE[2:]])
			else:
				require(not stops)
		if retry == "once":
			require(("seek", 0) in m.events and m.read(PENDING, 1))
		elif retry in ("cancel", "late"):
			require(not m.read(LENGTH, 1) and not m.read(COMMENT, 1))


def cards(pair):
	for clusters in (1000, 5000, 90000):
		disk = Session(pair, 2, clusters, 1, 2048)
		content = b";"+b"a"*507+b"\nG1 X-3.25 Y2.125\nM117 SD print:G28"
		require(disk.call(opened, mode=3) == 0)
		pair.write(BUF, content)
		require(disk.call(direct, "file_write", len(content)) == 0)
		disk.call(close)
		require(disk.call(opened) == 0)
		reports.configure(pair, False)
		services(pair)
		pair.write(RESENDS, 255, 1)
		pair.write(SIZE, len(content))
		pair.write(FILE+ACTIVE, 1, 1)
		m = pair.original
		for field, code in ((8, 1), (6, 117), (8, 28)):
			disk.call(receive)
			require(m.read(PENDING, 1) == 1 and m.read(SLOT+field, 2) == code)
			require(m.read(FILE+OFFSET) == m.read(POSITION))
			if code == 117:
				require(m.string(m.read(SLOT+84)) == b"SD print")
			elif code == 1:
				require(m.read(SLOT+12) == 0xc0500000 and m.read(SLOT+16) == 0x40080000)
			pair.call("finish_command", SLOT)
		require(m.read(FILE+OFFSET) == len(content))
		require(disk.call(receive).startswith(b"Done printing file"))
		require(not m.read(FILE+ACTIVE, 1))
		disk.call(close)


def generated(pair):
	rng = Random(0x27924)
	for _ in range(500):
		aux = rng.choice((True, False))
		seed(pair, aux=aux, debug=rng.choice((0, 4)))
		data = b"".join(rng.choice((b"G90", b"m20", b"G28 Y.3", b"T12", b"N17", b"(a)", b"%",
			b"G33 L0", b"D-1.25", b"B.25", b"E.3e+2", b"X 3", b" ", b"*7", b":", b"\0", b";"))
			for _ in range(rng.randrange(1, 11))) + b"\n"
		ring(pair, data, aux, rng.randrange(96))
		receive(pair)


def verify(pair):
	with pair.intercept("buffer_write", *SERVICE):
		seed(pair)
		pair.call("m112_callback")
		pair.call("m112_notify")
		serial(pair)
		numbers(pair)
		timing(pair)
		generated(pair)
		with pair.intercept(*RETRY):
			files(pair)
		cards(pair)
