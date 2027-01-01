# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise the actual USB client, ARM monitor and slot applications entirely offline."""
from collections import deque
from unicorn import arm_const as arm
from dataclasses import replace
from io import BytesIO
from struct import pack_into
import sys
import zlib

from diagnostic_f103 import ORIGIN, check
from diagnostic_gpio import OUTPUTS
from diagnostic_package import archive
from diagnostic_test import VTOR
from usb_client import (Image, SerialLink, UpdateError, confirm_trial, decode, healthy, info, load_bundle, monitor, recover,
	packet, status, transfer, update, validate)
from usb_f103 import PREFIX, SIZE, SLOTS, header, images
from usb_model import Machine


class Cable:
	"""The same byte framing as pyserial. Firmware provides every reply."""
	def __init__(self, board):
		self.board = board
		self.pending = deque()
		self.records = []
		self.partial = bytearray()
		self.reject_once = set()
		self.delays = set()
		self.after_write = False
		self.bad_health = False
		self.lose_confirmation = False
		self.lose_request = False

	def client(self):
		return SerialLink(self, pause=self.delays.add)

	def write(self, data):
		check(len(data) == 1 and not self.pending)
		self.partial.extend(data)
		if data != b"\n":
			return 1
		data = bytes(self.partial)
		self.partial.clear()
		self.records.append(data)
		for prefix in tuple(self.reject_once):
			if data.startswith(prefix):
				self.reject_once.remove(prefix)
				program, erase = self.board.program, self.board.erase
				rows = self.board.transact(data, errors={0: 8})
				check(rows == ["ERR LINE"] and (program, erase) == (self.board.program, self.board.erase))
				self.pending.append((rows[0]+"\r\n").encode())
				return 1
		if data.startswith(b"!K") and self.lose_request:
			self.lose_request = False
			return 1
		rows = self.board.transact(data)
		if data.startswith(b"!W"):
			self.after_write = True
		if self.after_write and self.bad_health and data == b"STATUS\n":
			self.bad_health = False
			rows = ["SIMULATED MISSING LOCKS", "ok"]
		if data.startswith(b"!K") and rows == ["OK K"]:
			self.board.protected = self.board.get(VTOR)-PREFIX
			if self.lose_confirmation:
				self.lose_confirmation = False
				return 1
		self.pending.extend((row+"\r\n").encode() for row in rows)
		return 1

	def read_until(self, sep, limit):
		check(sep == b"\n" and limit >= 80)
		return self.pending.popleft() if self.pending else b""

	def reset_input_buffer(self):
		self.pending.clear()


class BlockCable(Cable):
	"""Check bulk writes at the PC boundary and pass the same bytes to the ARM monitor."""
	stopbits = 2

	def __init__(self, board):
		super().__init__(board)
		self.blocks = []

	def client(self):
		return SerialLink(self, pause=self.delays.add, block_writes=True)

	def write(self, data):
		if len(data) == 1:
			return super().write(data)
		check(not self.partial and not self.pending and data.startswith(b"!D"))
		check(data.endswith(b"\n") and data.count(b"\n") == 1 and len(data) <= 531)
		self.blocks.append(data)
		self.partial.extend(data[:-1])
		super().write(b"\n")
		return len(data)


def serial_modes():
	from types import SimpleNamespace
	from unittest.mock import patch
	from usb_client import update_link

	# Use a stand-in for the optional pyserial dependency. Opening with
	# asserted control lines can restart the Q5 before the first query.
	def closed(**settings):
		check(settings["port"] is None and settings["baudrate"] == 115200)
		return SimpleNamespace(**settings)

	serial = SimpleNamespace(Serial=closed, STOPBITS_ONE=1, STOPBITS_TWO=2)
	with patch.dict(sys.modules, {"serial": serial}):
		for mode in (None, "block", "quick", "slow"):
			link = update_link("SIM") if mode is None else update_link("SIM", mode=mode)
			check(link.port.port == "SIM" and link.port.dtr is False and link.port.rts is False)
			check(link.block_writes == (mode in (None, "block")) and link.quick_blocks == (mode == "quick"))
			check(link.port.stopbits == (2 if link.block_writes else 1))
		check("Unknown USB transfer mode" in rejected(update_link, "SIM", mode="unknown"))
	print("PASS closed 115200 port, control lines, default block mode and legacy 8N1 modes", flush=True)


def block_pacing():
	from unittest.mock import patch

	class Wire(BlockCable):
		def __init__(self, responses):
			super().__init__(None)
			self.responses = deque(responses)
			self.times, self.intervals = [], []

		def write(self, data):
			if len(data) != 1:
				check(data.startswith(b"!D") and data.endswith(b"\n"))
				self.blocks.append(data)
			self.partial.extend(data)
			if data.endswith(b"\n"):
				self.records.append(bytes(self.partial))
				self.partial.clear()
				self.intervals.append(set(self.times))
				self.times.clear()
				reply = self.responses.popleft()
				if reply:
					self.pending.append(reply)
			return len(data)

		def delay(self, seconds):
			if seconds != .13:
				self.times.append(seconds)

	part = bytes(range(256))
	line = packet("D00000000"+part.hex().upper())
	frame = (line+"\n").encode()
	ack = b"OK D 00000100\r\n"
	check(len(frame) == 531)
	w = Wire([b"ERR LINE\r\n", b"ERR LINE\r\n", ack, b"OK W\r\n", ack])
	link = SerialLink(w, pause=w.delay, block_writes=True)
	check(link.request(line) == ack.decode().strip())
	check(link.request("!W") == "OK W" and link.request(line) == ack.decode().strip())
	check(w.blocks == [frame] and w.records == [frame, frame, frame, b"!W\n", frame])
	check(w.intervals == [set(), {.00065}, {.0024}, {.0024}, {.0024}] and not link.block_writes and not link.quick_blocks)
	w = Wire([None, ack])
	link = SerialLink(w, pause=w.delay, block_writes=True)
	with patch("usb_client.time.monotonic", side_effect=(0, 0, 4)):
		try:
			link.request(line)
		except TimeoutError:
			check(not link.block_writes and link.quick_blocks)
		else:
			raise AssertionError("Missing data reply")
	check(link.request(line) == ack.decode().strip() and w.records == [frame, frame])
	check(w.intervals == [set(), {.00065}])
	with patch.object(w, "write", return_value=len(frame)-1) as short:
		check("Short USB block write" in rejected(w.client().request, line))
		short.assert_called_once_with(frame)
	w.stopbits = 1
	check("two stop bits" in rejected(w.client))
	item = Image("B", 2, len(part), zlib.crc32(part))
	for reply, reason in ((b"OK D 00000101\r\n", "Wrong block acknowledgement"), (b"ERR Q5\r\n", "ERR Q5")):
		w = Wire([b"OK V\r\n", reply])
		check(reason in rejected(transfer, w.client(), item, part, False))
		check(w.blocks == [frame] and len(w.records) == 2)
	w = Wire([b"OK V\r\n", ack, b"CHECKED 00000000\r\n"])
	check("Final checksum mismatch" in rejected(transfer, w.client(), item, part, False))
	check(w.blocks == [frame] and len(w.records) == 3 and w.records[-1].startswith(b"!F"))
	print("PASS block writes, short write, wrong ACK, bad CRC, lost reply and two pacing fallbacks", flush=True)


def block_update(raw, slots, names):
	first, second = target(slots, "A", 1), target(slots)
	b = start(raw, names, first, 0x8552)
	active = b.flash_snapshot("A")
	cable = BlockCable(b)
	check(update(cable.client(), slots, install=True) == second)
	data = slots["B"]
	expected = [(packet(f"D{i:08X}"+data[i:i+256].hex().upper())+"\n").encode()
		for i in range(0, len(data), 256)]
	check(cable.blocks == expected+expected and len(expected[-1]) < 531)
	check(b.flash_snapshot("A") == active and b.flash_snapshot("B")[PREFIX:PREFIX+len(data)] == data)
	check(b.erase == pages(len(data)) and b.flash_snapshot("B")[:32] == header("B", data, 2))
	check(status(cable.client()).startswith("OpenQ5 USB APP B sequence 2 "))
	print("PASS bulk RAM and flash packets match, protected slot intact and ARM default confirmed", flush=True)


def lost_flash_ack(raw, slots, names):
	from itertools import count
	from unittest.mock import patch

	# Lose the first reply after the monitor actually programs data.
	# The retry must repeat that line without a second erase or program.
	class LostReply(BlockCable):
		lost = None
		retried = False

		def read_until(self, sep, limit):
			reply = super().read_until(sep, limit)
			if not reply.startswith(b"OK D ") or not self.board.program:
				return reply
			state = self.records[-1], reply, self.board.erase, self.board.program
			if self.lost is None:
				self.lost = state
				return b""
			if not self.retried:
				check(state == self.lost and self.records[-2] == self.records[-1])
				self.retried = True
			return reply

	first = target(slots, "A", 1)
	b = start(raw, names, first)
	active = b.flash_snapshot("A")
	cable = LostReply(b)
	link = cable.client()
	with patch("usb_client.time.monotonic", side_effect=count(step=0.1)):
		check(update(link, slots, install=True) == target(slots))
	check(cable.retried and link.quick_blocks and not link.block_writes and .00065 in cable.delays)
	check(b.erase == pages(len(slots["B"])) and b.flash_snapshot("A") == active)
	check(b.flash_snapshot("B")[PREFIX:PREFIX+len(slots["B"])] == slots["B"])
	print("PASS lost flash reply, duplicate acknowledged without a second erase or program", flush=True)


def pacing():
	# Data is the only traffic that changes. On a rejected line the PC
	# must resend the same bytes more slowly and keep the slower setting.
	class Wire(Cable):
		def __init__(self, responses):
			super().__init__(None)
			self.responses = deque(responses)
			self.times, self.packets = [], []

		def write(self, data):
			if data == b"\n":
				self.packets.append((bytes(self.partial), tuple(self.times)))
				self.partial.clear()
				self.times.clear()
				response = self.responses.popleft()
				if response:
					self.pending.append(response)
			else:
				check(len(data) == 1)
				self.partial.extend(data)
			return 1

		def delay(self, seconds):
			if seconds != .13:
				self.times.append(seconds)

	lines = ("!V", "!D00000000", "!D00000100", "!F", "!W", "!D00000000", "!T", "!K", "Q5?")
	for quick, reject in ((False, False), (True, False), (True, True)):
		w = Wire([b"ACK\r\n"]*len(lines))
		if reject:
			w.responses.insert(1, b"ERR LINE\r\n")
		link = SerialLink(w, pause=w.delay, quick_blocks=quick)
		for line in lines:
			check(link.request(line) == "ACK")
		check(not w.responses and not w.partial and not w.pending)
		expected = list(lines)
		if reject:
			expected.insert(2, lines[1])
		check([data.decode() for data, _ in w.packets] == expected)
		for index, (data, times) in enumerate(w.packets):
			fast = data == b"!K" or (data.startswith(b"!D") and quick and (not reject or index == 1))
			step = .00065 if fast else .0024 if data.startswith(b"!") else .0012
			check(times == (step,)*len(data), index, times)
		check(link.quick_blocks == (quick and not reject))
	from unittest.mock import patch
	w = Wire([None, b"ACK\r\n"])
	link = SerialLink(w, pause=w.delay, quick_blocks=True)
	with patch("usb_client.time.monotonic", side_effect=(0, 0, 4)):
		try:
			link.request(lines[1])
		except TimeoutError:
			check(not link.quick_blocks and len(w.packets) == 1)
		else:
			raise AssertionError("Missing data reply")
	check(link.request(lines[1]) == "ACK" and w.packets[0][0] == w.packets[1][0])
	check(set(w.packets[0][1]) == {.00065} and set(w.packets[1][1]) == {.0024})
	print("PASS per-byte USB pacing, optional data spacing and slow fallback after a rejected block", flush=True)
	# DEV-20 returned OK K after the three-second deadline. The PC must
	# wait for that reply before asking which slot the board selected.
	target_image = Image("B", 20, 70928, 0x4011e373)
	for slot in ("B", "A"):
		reply = f"OQ5/1 APP {slot} 00000014 00011510 4011E373 OK\r\n".encode()
		w = Wire([b"OK K\r\n", reply])
		w.pending.append(b"")
		link = SerialLink(w, pause=w.delay)
		with patch("usb_client.time.monotonic", side_effect=(0, 0, 3.25, 3.25, 3.25)):
			if slot == "B":
				check(confirm_trial(link, target_image) == "APP")
			else:
				check("Expected confirmed image not observed" in rejected(confirm_trial, link, target_image))
		check([data.decode() for data, _ in w.packets] == [packet("K"+target_image.fields()), "Q5?"])
		check(not w.pending and not w.responses)
	print("PASS delayed confirmation, one status query and refusal of the wrong slot", flush=True)


def fragmented_replies():
	# A timeout may split a line, even after CR. No command may be sent
	# twice because its correctly framed reply crossed a read boundary.
	class Fragmented(Cable):
		def __init__(self, fragments):
			super().__init__(None)
			self.fragments = fragments

		def write(self, data):
			if data == b"\n":
				check(not self.records, "Repeated request on a partial reply")
				self.records.append(bytes(self.partial))
				self.pending.extend(self.fragments)
			else:
				self.partial.extend(data)
			return len(data)

	message = b"STAGED 88FED147\r\n"
	for split in range(1, len(message)):
		wire = Fragmented([message[:split], b"", message[split:]])
		check(wire.client().request("!F") == "STAGED 88FED147")
		check(wire.records == [b"!F"] and not wire.pending)
	wire = Fragmented([b"READY LOCK", b"ED ADC:OK PANEL:OK\r", b"\n", b"o", b"k\r\n"])
	check(wire.client().request("CHECK?") == "READY LOCKED ADC:OK PANEL:OK")
	for parts in ([b"B"*125, b"A"*32+b"\n"], [b"START", b"\xff\n"]):
		rejected(Fragmented(parts).client().request, "!F")


def rejected(function, *args, **kwargs):
	try:
		function(*args, **kwargs)
	except UpdateError as error:
		return str(error)
	raise AssertionError("Expected the PC client to stop")


def target(slots, slot="B", seq=2):
	return Image(slot, seq, len(slots[slot]), zlib.crc32(slots[slot]))


def start(raw, names, expected, lcd=0xffff):
	b = Machine(raw, names, lcd)
	check(decode(b.transact()[-1]) == ("BOOT", expected, "OK"))
	b.protected = SLOTS[expected.slot]
	check(decode(b.auto()[-1]) == ("APP", expected, "OK"))
	healthy(b)
	return b


def pages(length):
	return (PREFIX+length+2047)//2048


def final_blocks(raw, slots, names):
	# A valid application can end on a page boundary or just four bytes later.
	# Pad the linked image after its code. Never launch or confirm a test variant.
	old, new = target(slots, "A", 1), target(slots)
	b = start(raw, names, old)
	monitor(b, old)
	size = pages(new.length)*2048-PREFIX
	for length in (size, size+4):
		data = slots["B"].ljust(length, b"\xa5")
		item = replace(new, length=length, crc=zlib.crc32(data))
		before = b.cold_image()
		transfer(b, item, data, False)
		check(b.cold_image() == before)
		erased = b.erase
		transfer(b, item, data, True)
		check(b.erase-erased == pages(length))
		check(b.flash_snapshot("B")[PREFIX:PREFIX+length] == data)
		start(b.cold_image(), names, old)


def complete(raw, slots, names):
	first, second = target(slots, "A", 1), target(slots)
	b = start(raw, names, first, 0x8552)
	cable = Cable(b)
	cable.reject_once = {b"Q5ENTER", b"!V", b"!D00000000", b"!K"}
	link = cable.client()
	check(status(link) == f"OpenQ5 USB APP A sequence 1 {first.length} bytes CRC {first.crc:08X} OK")
	before = b.cold_image()
	check(update(link, slots) == first and b.cold_image() == before and not b.erase and not b.program)
	check(b.panel.png() and not b.card.starts and b.panel.reg[0x36] == 0x64)
	old = b.flash_snapshot("A")
	cable.lose_request = True
	result = update(link, slots, install=True)
	check(result == second and b.flash_snapshot("A") == old)
	check(not cable.reject_once and not cable.lose_request and {0.00065, 0.0012, 0.0024, 0.13} <= cable.delays)
	attempts = [i for i, data in enumerate(cable.records) if data.startswith(b"!K")]
	check(len(attempts) == 3)
	check(cable.records[attempts[1]+1:attempts[2]] == [b"Q5?\n", b"M115\n", b"STATUS\n", b"Q5?\n"])
	check(b.get(VTOR) == SLOTS["B"]+PREFIX and b.erase == pages(second.length))
	check(b.flash_snapshot("B")[:32] == header("B", slots["B"], 2))
	check(b.flash_snapshot("B")[PREFIX:PREFIX+second.length] == slots["B"])
	check(b.cold_image()[:SLOTS["A"]-ORIGIN] == before[:SLOTS["A"]-ORIGIN])
	ab = b.cold_image()
	b = start(ab, names, second, 0x9341)
	check(b.panel.reg[0x36] == 0x28)
	old = b.flash_snapshot("B")
	reply_loss = Cable(b)
	reply_loss.lose_confirmation = True
	next_a = update(reply_loss.client(), slots, install=True)
	check(not reply_loss.lose_confirmation and sum(r.startswith(b"!K") for r in reply_loss.records) == 1)
	check(next_a == target(slots, "A", 3) and b.flash_snapshot("B") == old)
	check(b.flash_snapshot("A")[PREFIX:PREFIX+next_a.length] == slots["A"])
	start(b.cold_image(), names, next_a)
	check(b.erase == pages(next_a.length))
	return ab


def damage(ab, slots, names):
	# A broken candidate, torn header or partly programmed confirmation must
	# never win selection. Do not repair or erase the broken slot during boot.
	for offset in (0, 4, 8, 12, 16, 20, 24, 28, 30, PREFIX, PREFIX+305, PREFIX+1024):
		bad = bytearray(ab)
		bad[SLOTS["B"]-ORIGIN+offset] ^= 0x40
		b = start(bytes(bad), names, target(slots, "A", 1))
		check(not b.erase and not b.program)
	for offset, value in ((0, 0), (4, SLOTS["A"]+513), (8, ORIGIN+1), (28, 1),
			(304, 0), (308, SLOTS["A"]+PREFIX)):
		# Coherent CRC over intentionally invalid vectors or contract.
		bad = bytearray(ab)
		payload = bytearray(slots["B"])
		pack_into("<I", payload, offset, value)
		base = SLOTS["B"]-ORIGIN
		bad[base:base+32] = header("B", payload, 2)
		bad[base+PREFIX:base+PREFIX+len(payload)] = payload
		start(bytes(bad), names, target(slots, "A", 1))
	bad = bytearray(ab)
	for slot in SLOTS.values():
		bad[slot-ORIGIN] = 0
	b = Machine(bytes(bad), names)
	check(b.transact() == ["OQ5/1 BOOT NO VALID SLOT"])
	wire = Cable(b)
	check("NO VALID SLOT" in rejected(status, wire.client()) and wire.records == [b"Q5?\n"])
	check(b.request("Q5RUN") == "ERR Q5")
	rejected(update, b, slots, install=True)
	check(not b.erase and not b.program)


def blocks(b, image, data, count):
	check(b.request(packet("W"+image.fields())) == "OK W")
	for offset in range(0, count*256, 256):
		part = data[offset:offset+256]
		line = packet(f"D{offset:08X}"+part.hex().upper())
		check(b.request(line) == f"OK D {offset+len(part):08X}")


def failures(raw, slots, names):
	old, new = target(slots, "A", 1), target(slots)
	for fault in ("unlock", "erase", "program", "density"):
		b = start(raw, names, old)
		b.failed = fault
		if fault == "density":
			b.put(0x1ffff7e0, 256, 2)
		monitor(b, old)
		rejected(transfer, b, new, slots["B"], True)
		check(b.locked and not b.card.starts)
		start(b.cold_image(), names, old)
	b = start(raw, names, old)
	monitor(b, old)
	for item in (old, replace(new, slot="A"), replace(new, sequence=0), replace(new, sequence=3),
			replace(new, length=0), replace(new, length=SIZE), replace(new, length=517)):
		check(b.request(packet("W"+item.fields())) == "ERR Q5")
	for line in ("!", "!X", "A"*550, packet("F"+new.fields()), packet("T"+new.fields()),
			packet("K"+new.fields()), packet("D00000000FFFFFFFF"), "!W"+new.fields()+"00000000"):
		check(b.request(line).startswith("ERR"))
	for mask in (1, 2, 4, 8):
		data = (packet("W"+new.fields())+"\n").encode()
		check(b.transact(data, errors={5: mask}) == ["ERR LINE"])
	check(not b.erase and not b.program)
	blocks(b, new, slots["B"], 1)
	for offset in (0, 512, 0xffffff00):
		check(b.request(packet(f"D{offset:08X}"+"AB"*256)) == "ERR Q5")
	check(b.request(packet("F"+new.fields())) == "ERR Q5")
	check(not b.erase and not b.program)
	check(decode(b.auto(12000001)[-1]) == ("APP", old, "OK"))
	monitor(b, old)
	rejected(transfer, b, replace(new, crc=new.crc ^ 1), slots["B"], True)
	start(b.cold_image(), names, old)
	total = (new.length+255)//256
	for count in (1, 6, total//2, total):
		b = start(raw, names, old)
		monitor(b, old)
		blocks(b, new, slots["B"], count)
		start(b.cold_image(), names, old)
	b = start(raw, names, old)
	monitor(b, old)
	b.dropped = {"00000000", "00000500", f"{(total-1)*256:08X}"}
	transfer(b, new, slots["B"], True)
	check(not b.dropped and b.erase == pages(new.length))
	start(b.cold_image(), names, old)
	check(b.request(packet("T"+replace(new, sequence=4).fields())) == "ERR Q5")
	check(decode(b.request(packet("T"+new.fields()), transition=True)) == ("APP", new, "TRIAL"))
	start(b.cold_image(), names, old)
	check(b.request(packet("K"+old.fields())) == "ERR Q5")
	check(b.request(packet("K"+replace(new, crc=new.crc ^ 1).fields())) == "ERR Q5")
	# A missed confirmation plus a subsequent lock failure must leave B a trial.
	wire = Cable(b)
	wire.lose_request = wire.after_write = wire.bad_health = True
	before = b.cold_image()
	rejected(confirm_trial, wire.client(), new)
	check(sum(line.startswith(b"!K") for line in wire.records) == 1)
	check(before == b.cold_image() and info(b) == ("APP", new, "TRIAL"))
	b.failed = "unlock"
	check(b.request(packet("K"+new.fields())) == "ERR Q5")
	start(b.cold_image(), names, old)
	b = start(raw, names, old)
	wire = Cable(b)
	wire.bad_health = True
	rejected(update, wire.client(), slots, install=True)
	check(not any(line.startswith(b"!K") for line in wire.records))
	check(info(b) == ("APP", old, "OK"))
	start(b.cold_image(), names, old)
	monitor(b, old)
	check(recover(b) == old and info(b) == ("APP", old, "OK"))
	for name in SLOTS:
		for data in (slots[name][:-4], slots["B" if name == "A" else "A"],
				slots[name][:-1]+bytes([slots[name][-1]^1])):
			rejected(validate, name, data)


def safety(raw, slots, names):
	for port, pin, high in OUTPUTS:
		b = Machine(raw, names)
		b.transact()
		b.put(port+12, (b.get(port+12) & ~(1 << pin)) | ((1-high) << pin), 4)
		b.rx.extend((byte, 0) for byte in (packet("W"+target(slots).fields())+"\n").encode())
		b.tx.clear()
		b.u.emu_start(b.u.reg_read(arm.UC_ARM_REG_PC) | 1, 0, count=4200)
		check(not b.tx and not b.program and not b.erase and b.get(VTOR) == ORIGIN)
		b.guard.check_idle()


def bundles(slots):
	a, b = slots["A"], slots["B"]
	expected = {"A.slot": a, "B.slot": b}
	check(load_bundle(BytesIO(archive(expected))) == slots)
	for files in ({"A.slot": a}, {**expected, "extra.slot": a}, {"A.slot": b, "B.slot": a},
			{**expected, "A.slot": a[:-4]}, {**expected, "B.slot": b[:-1]+bytes([b[-1]^1])}):
		rejected(load_bundle, BytesIO(archive(files)))


def verify():
	raw, slots, names = images()
	for slot in slots:
		validate(slot, slots[slot])
	pacing()
	serial_modes()
	block_pacing()
	block_update(raw, slots, names)
	lost_flash_ack(raw, slots, names)
	fragmented_replies()
	bundles(slots)
	print("PASS USB archive and five invalid bundles", flush=True)
	ab = complete(raw, slots, names)
	print("PASS paced RAM check, rejected lines, A-B-A, both displays, cold defaults and exact byte comparison", flush=True)
	final_blocks(raw, slots, names)
	print("PASS page-aligned and four-byte final blocks in RAM and staging", flush=True)
	damage(ab, slots, names)
	print("PASS 12 damaged slots, six incorrect contracts with correct CRC and no valid slot", flush=True)
	failures(raw, slots, names)
	print("PASS flash failures, interrupted uploads, lost confirmation request and reply, lock failure and failed trial", flush=True)
	safety(raw, slots, names)
	print("PASS all 13 actuator fault checks and no SD access", flush=True)


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	verify()
