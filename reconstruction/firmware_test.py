# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Run the native ARM slots with modeled peripherals and the installed USB1 ABI."""
from struct import pack_into
import sys

import unicorn as uc
from unicorn import arm_const as arm

from diagnostic_card import filesystem
from diagnostic_devices import ADC, PC, RCC, Sensors
from diagnostic_f103 import ORIGIN, check
from diagnostic_test import GPIOA, GPIOC, USART, VTOR
from firmware_f103 import OUT, images
from usb_f103 import PREFIX, SLOTS, unpack_slot
from usb_model import Machine

IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-03"
LOCKS = "DIAG ONLY HEAT:LOCKED MOTION:LOCKED WRITES:OFF"
ROOM = "ok T:25.0 /0.0 B:20.0 /0.0 @:0 B@:0"
DEFAULT = "Q5 grid=10 rim=0 source=DEFAULT"
INVALID = "Q5 grid=0 rim=0 source=UNAVAILABLE"
MODE = 0x1e0001


class Calibrated(Sensors):
	def __init__(self, owner):
		super().__init__(owner)
		self.stages = []
		self.calibrating = self.stall = self.cleared = 0
		self.offsets = {0: 0, 63: 0, 45: 0}
		self.glitches = {}

	def write(self, addr, width, value):
		b = self.board
		if addr != ADC+8:
			return super().write(addr, width, value)
		check(width == 4 and b.get(RCC+0x18) & 512 and not b.get(PC) & 255)
		if not value:
			self.calibrating = self.cleared = 0
			self.pending = None
			return True
		check(not self.calibrating and self.pending is None)
		timing = b.get(ADC+12)
		check(timing in (45, 63, 63 | 7 << 21))
		if value & (1 << 23):
			check(timing == 63 | 7 << 21 and self.cleared == 4)
			if value == MODE | 1 << 23:
				return True
			check(value == (MODE | 3 << 22) and b.get(ADC+0x34) == 17 and b.get(ADC+8) & (1 << 23))
			self.samples.append(17)
			self.pending = 300 if self.samples[-2] != 17 else 1489
			self.polls = 0
		elif value == MODE:
			if not b.get(ADC+8) & (1 << 23):
				self.cleared = 0
		elif value in (MODE+8, MODE+4):
			check(b.get(ADC+8) & 1 and timing == 63)
			check(self.cleared == (0 if value == MODE+8 else 8))
			self.calibrating = value-MODE
			self.stages.append(self.calibrating)
			self.polls = 0
		else:
			check(value == (MODE | 1 << 22))
			channel = b.get(ADC+0x34)
			check(channel in self.inputs)
			self.samples.append(channel)
			offset = self.offsets[timing if self.cleared == 4 else 0]
			self.pending = self.glitches.get(len(self.samples), self.inputs[channel]+offset)
			self.polls = 0
		return True

	def read(self, addr, width):
		if addr != ADC+8:
			return super().read(addr, width)
		check(self.calibrating and width == 4)
		self.polls += 1
		if self.polls >= 3 and self.calibrating != self.stall:
			self.cleared = self.calibrating
			self.calibrating = 0
			self.board.put(addr, MODE, 4)
		return True


class Native(Machine):
	allow_card_reads = True

	def __init__(self, raw, names, lcd=0xffff):
		super().__init__(raw, names, lcd)
		self.sensors = Calibrated(self)

	def rx_interrupt(self):
		return self.get(VTOR) != ORIGIN and self.get(USART+12, 2) == 0x202c and self.get(0xe000e104) == 128 \
			and self.get(0xe000e427, 1) == 128

	def write(self, u, access, addr, width, value, context):
		if addr in (0xe000e104, 0xe000e427):
			check(self.get(VTOR) in (SLOTS["A"]+PREFIX, SLOTS["B"]+PREFIX))
			check(width == (4 if addr == 0xe000e104 else 1) and value == 128)
			check(self.u.reg_read(arm.UC_ARM_REG_PRIMASK) == 1)
			self.guard.check_idle()
			return
		super().write(u, access, addr, width, value, context)

	def interrupt(self, data, error=None):
		# Execute the actual vector handler with an emulated exception
		# frame. Keep the interrupted foreground register state intact.
		u = self.u
		check(self.rx_interrupt() and not self.rx)
		handler = self.get(self.get(VTOR)+55*4)
		foreground = u.context_save()
		sp = u.reg_read(arm.UC_ARM_REG_MSP)-32
		for i, byte in enumerate(data):
			self.rx.append((byte, 8 if error == i else 0))
			u.reg_write(arm.UC_ARM_REG_MSP, sp)
			u.reg_write(arm.UC_ARM_REG_LR, ORIGIN | 1)
			u.reg_write(arm.UC_ARM_REG_XPSR, 1 << 24)
			u.reg_write(arm.UC_ARM_REG_PRIMASK, 0)
			u.emu_start(handler, ORIGIN, count=500)
			check(not self.rx and u.reg_read(arm.UC_ARM_REG_PC) == ORIGIN and u.reg_read(arm.UC_ARM_REG_MSP) == sp)
		u.context_restore(foreground)

	def boot(self, name="A"):
		self.protected = SLOTS[name]
		check(self.transact() and not self.card.starts)
		rows = self.auto()
		check(self.get(VTOR) == SLOTS[name]+PREFIX and rows[:2] == [IDENTITY, LOCKS], rows)
		check(not self.card.starts and self.locked)
		return self

	def command(self, text):
		return self.transact((text+"\n").encode("ascii"))

	def expect(self, text, *rows):
		reply = self.command(text)
		check(reply == list(rows), text, rows, reply)

	def tick_us(self, us=40000):
		check(not self.auto(us) and not self.elapsed)


def sensor_tests(raw, names):
	b = Native(raw, names).boot()
	s = b.sensors
	check(s.stages == [8, 4] and s.samples == [11, 10]*64)
	b.expect("M105", ROOM)
	s.offsets = {0: -48, 63: 0, 45: -4}
	b.expect("ADC?", "RAW 239.5 T:3864 [3864..3864] B:3900 [3900..3900]",
		"CAL 239.5 T:3912 [3912..3912] B:3948 [3948..3948]",
		"CAL 55.5 T:3908 [3908..3908] B:3944 [3944..3944]",
		"VREFINT ADC:1489", "TOOL 25.0 C  ADC 3912", "BED  20.0 C  ADC 3948", "ok")
	check(s.samples[-161:-128] == [17]*33)
	check(s.stages == [8, 4]*2 and b.get(ADC+12) == 63)
	b.expect("M105", ROOM)
	for value, count in ((0, 1), (4095, 2)):
		s.glitches[len(s.samples)+count] = value
		reply = b.command("M105")
		check(reply[0] == "Error:Temperature unavailable" and "ADC" in reply[count], reply)
		b.expect("M105", ROOM)
	s.failed = len(s.samples)+384+5
	b.expect("ADC?", "ADC REF TIMEOUT", "Error:ADC comparison failed")
	check(b.get(ADC+12) == 63 and not b.get(ADC+8))
	s.failed = None
	check(b.command("ADC?")[-1] == "ok")
	s.failed = len(s.samples)+23
	check("ADC READ TIMEOUT" in b.command("M105")[1])
	b.expect("STATUS", LOCKS, "ok")
	s.failed = None
	check("ADC READ TIMEOUT" in b.command("M105")[1])
	check("ok" == b.command("ADC?")[-1])
	b.expect("M105", ROOM)
	for bit, fault in ((8, "ADC RESET TIMEOUT"), (4, "ADC CAL TIMEOUT")):
		b = Native(raw, names)
		b.sensors.stall = bit
		b.boot()
		check(not b.sensors.samples and not b.get(ADC+8))
		check(fault in b.command("M105")[1])
		b.expect("ADC?", fault, "Error:ADC comparison failed")
		b.expect("STATUS", LOCKS, "ok")
		b.sensors.stall = 0
		check(b.command("ADC?")[-1] == "ok")
		b.expect("M105", ROOM)
	print("PASS calibration order, timing selection, rails, timeout and retry", flush=True)


def profile(b, fields, *, base=2048, spc=8, jobs=1):
	c = b.card
	c.scenario = "hc" if base else "sdsc"
	start = filesystem(c, base=base, spc=spc, size=len(fields))
	sector = start+69998*spc
	c.sectors[sector] = bytearray(fields.ljust(512, b" "))
	for i in range(jobs):
		index, pos = divmod(5+i, 16)
		root = c.sectors[start+index]
		entry = pos*32
		root[entry:entry+11] = (f"PLATE{i:03d}GCO").encode()
		root[entry+11] = 32
		pack_into("<HI", root, entry+26, 301+i, 2300+i)
	return start, sector


def storage_tests(raw, names):
	b = Native(raw, names).boot()
	c = b.card
	b.expect("M503", DEFAULT, "ok")
	_, config = profile(b, b"grid=13\r\nrim=89\r\n")
	b.tick_us(3000000)
	check(c.addresses[-1] == config and c.starts == 1, c.addresses)
	b.expect("M503", "Q5 grid=13 rim=89 source=Q5.CFG", "ok")
	b.expect("M20", "Begin file list", "PLATE000.GCO", "End file list", "ok")
	c.fail_lba = config
	check("Q5.CFG READ ERROR" in b.command("FILES?"))
	b.expect("M503", INVALID, "ok")
	for grid in range(5, 14):
		_, config = profile(b, f"grid={grid}".encode(), base=0, spc=1)
		check("SD READY" in b.command("SD?") and c.addresses[-1] == config)
		b.expect("M503", f"Q5 grid={grid} rim=0 source=Q5.CFG", "ok")
	for invalid in (b"", b"grid=4", b"grid=14", b"grid=9\r", b"grid=9\n\n",
			b"grid=8\nrim=90", b"grid=9\ngrid=9", b"grid=9\nrim=89\nrim=89",
			b"grid=9\nM24", b"grid=9\x00", b"M104 S230", b"rim=89", b"x"*129):
		profile(b, invalid)
		reply = b.command("M21")
		check("Q5.CFG INVALID" in reply, invalid, reply)
		b.expect("M503", INVALID, "ok")
	start, _ = profile(b, b"grid=7", jobs=34)
	c.sectors[start+40][:32] = bytes(32)
	reply = b.command("M20")
	check(len(reply) == 36 and reply[32] == "PLATE031.GCO" and reply[-2] == "Warning:List truncated")
	b.expect("M503", DEFAULT, "ok")
	c.scenario = "empty"
	b.expect("M20", "SD NO V2 RESPONSE", "Error:Card unavailable")
	b.expect("M503", INVALID, "ok")
	check(not b.program and not b.erase and 0 < b.stack_sample() < 4096)
	print("PASS FAT32 partition, superfloppy, cross-cluster directory, SD errors, grid 5..13 and invalid settings",
		"scans", c.starts, "stack used", b.stack_sample(), flush=True)


def commands(raw, names):
	b = Native(raw, names).boot()
	b.expect("M115", IDENTITY, "ok")
	b.expect("STATUS", LOCKS, "ok")
	b.expect("CHECK?", "NOT READY", "ok")
	b.expect("M114", "Position unknown. Not homed.", "ok")
	b.expect("M119", "X     PA15  LOW   OPEN", "Y     PA12  LOW   OPEN", "Z     PC4   LOW   OPEN",
		"PROBE PA11  HIGH  OPEN", "ok")
	for mask in range(16):
		b.put(GPIOA+8, ((mask & 1) << 15) | ((mask & 2) << 11) | int(not mask & 8) << 11, 4)
		b.put(GPIOC+8, (mask & 4) << 2, 4)
		rows = b.command("M119")
		check(len(rows) == 5 and rows[-1] == "ok")
		check(all(row.endswith("ACTIVE" if mask & (1 << i) else "OPEN") for i, row in enumerate(rows[:4])))
	disabled = ("G0 X1", "G1 E10", "G28", "G29", "G33", "M17", "M23 plate.gco", "M24",
		"M28 a.txt", "M30 a.txt", "M32 plate.gco", "M42 P0 S1", "M104 S40", "M109 S40", "M106",
		"M140 S35", "M190 S35", "M500", "M502", "M999", "M303", "M18", "M115 extra")
	for line in disabled:
		b.expect(line, "Error:Command disabled")
	for text in ("M115\0", "M115"+" "*156, "Q5ENTER\x1b"):
		b.expect(text, "ERR LINE")
	for bit in (1, 2, 4, 8):
		check(b.transact(b"Q5ENTER\n", errors={3: bit}) == ["ERR LINE"])
	check(not b.transact(b"Q5EN"))
	b.tick_us(35000)
	b.expect("TER", "ERR LINE")
	for stop in ("M112", "M81"):
		b.expect(stop, "Error:Stopped. Outputs locked.")
		b.expect("STATUS", "STOPPED HEAT:LOCKED MOTION:LOCKED WRITES:OFF", "ok")
		b.expect("M105", ROOM)
		b.expect("M20", "Error:Stopped. Reset required.")
		b.expect("M999", "Error:Stopped. Reset required.")
		b.expect("!K", "ERR STOP")
	b.tick_us(4000000)
	check(not b.card.starts and not b.program and not b.erase and b.get(VTOR) == SLOTS["A"]+PREFIX)
	print("PASS serial framing, 16 input combinations, two stops and", len(disabled), "disabled commands", flush=True)


def touch(b, x, y, *, hold=False):
	if b.panel.identifier == 0x8552:
		raw = (201+round(y*3639/239), 3924-round(x*3572/319))
	else:
		raw = (3836-round(x*3436/319), 212+round(y*3593/239))
	for point, count in ((raw, 40 if hold else 2), ((0, 0), 2)):
		b.sensors.touch[0xd0], b.sensors.touch[0x90] = point
		for _ in range(count):
			b.tick_us()


def panel_tests(raw, names):
	for lcd in (0x8552, 0x9341):
		b = Native(raw, names, lcd).boot()
		profile(b, b"grid=13\nrim=89", jobs=6)
		panel = b.panel
		seen = set()

		def capture(name):
			check(not panel.remaining and not panel.inverted)
			data = panel.png()
			check(data not in seen, "Unchanged screen", name, lcd)
			seen.add(data)
			if lcd == 0x8552:
				(OUT/(name+".png")).write_bytes(data)

		capture("home")
		b.expect("CHECK?", "READY LOCKED ADC:OK PANEL:OK", "ok")
		for x, y, page in ((78, 70, "thermal"), (220, 136, "switches"), (85, 140, "files"),
				(60, 185, "profile"), (230, 186, "system")):
			touch(b, x, y)
			capture(page)
			if page == "profile":
				from native_survey_test import point
				for k in range(169):
					px, py, _ = point(13, 89, k)
					x, y = 84+int(px*72/7600), 123-int(py*72/7600)
					check(panel.screen[y*320+x] == (0x572f if k else 0xfe8a), "Missing survey node", k)
			if page == "files":
				b.expect("M503", "Q5 grid=13 rim=89 source=Q5.CFG", "ok")
				touch(b, 254, 185)
				capture("page2")
				touch(b, 44, 182)
				check(b.card.starts == 2)
			if page == "system":
				break
			touch(b, 264, 17)
		touch(b, 50, 180)
		capture("align")
		for point in ((24, 24), (295, 24), (295, 215), (24, 215), (160, 120)):
			touch(b, *point)
		check("PASS / RAM ONLY" in b.command("REPORT?"))
		touch(b, 238, 186)
		b.expect("STATUS", "STOPPED HEAT:LOCKED MOTION:LOCKED WRITES:OFF", "ok")
		capture("stop")
		b.expect("CHECK?", "NOT READY", "ok")
		check(not b.erase and not b.program and b.stack_sample() < 4096)
		print("PASS panel", hex(lcd), len(seen), "views, five-point alignment, stop", flush=True)


def previews(raw, names):
	from native_survey_test import point
	b = Native(raw, names).boot()
	for n in range(5, 14):
		for rim in (0, 89):
			profile(b, (f"grid={n}"+("\nrim=89" if rim else "")).encode())
			check("SD READY" in b.command("M21"))
			before = b.card.starts
			expected = ["PREVIEW ONLY 80 UNITS/MM"]
			for order in range(n*n):
				x, y, index = point(n, rim, order)
				expected.append(f"NODE {index} X:{x} Y:{y}")
			b.expect("GRID?", *expected, "ok")
			check(b.card.starts == before)
	profile(b, b"grid=14")
	check("Q5.CFG INVALID" in b.command("M21"))
	b.expect("GRID?", "NO PROFILE", "ok")
	b.expect("G33", "Error:Command disabled")
	check(not b.program and not b.erase)
	print("PASS serial preview of all 1578 survey points plus missing profile and disabled probing", flush=True)


def switches(raw, names):
	b = Native(raw, names).boot()
	keys = ("X", "Y", "Z", "PROBE")
	def set_inputs(mask):
		b.put(GPIOA+8, ((mask & 1) << 15) | ((mask & 2) << 11) | int(not mask & 8) << 11, 4)
		b.put(GPIOC+8, (mask & 4) << 2, 4)
		b.tick_us()
	for i in range(4):
		set_inputs(1 << i)
		set_inputs(0)
		b.expect("SWITCHES?", *(f"{name} OPEN HITS {int(j<i)}  RELEASES {int(j<i)}"
			for j, name in enumerate(keys)), "ok")
		set_inputs(1 << i)
		set_inputs(1 << i)
		check(b.command("SWITCHES?")[i] == keys[i]+" ACTIVE HITS 1  RELEASES 0")
		set_inputs(0)
		set_inputs(0)
	b.expect("SWITCHES?", *(name+" OPEN HITS 1  RELEASES 1" for name in keys), "ok")
	print("PASS switch history after bounce, contact and release on all four inputs", flush=True)


def uart(raw, names):
	b = Native(raw, names, 0x8552).boot()
	check(b.rx_interrupt())
	_, syms = unpack_slot((OUT/"A.elf").read_bytes(), "A")
	u = b.u
	start = syms["q5_adc_compare"] & ~1
	hook = u.hook_add(uc.UC_HOOK_CODE, lambda cpu, *args: cpu.emu_stop(), begin=start, end=start)
	b.rx.extend((byte, 0) for byte in b"ADC?\n")
	b.empty = 0
	u.emu_start(u.reg_read(arm.UC_ARM_REG_PC) | 1, 0, count=50000)
	u.hook_del(hook)
	check(u.reg_read(arm.UC_ARM_REG_PC) == start and not u.reg_read(arm.UC_ARM_REG_PRIMASK))
	b.interrupt(b"M115\nSTATUS\nM105\n")
	rows = b.transact()
	check(rows[0].startswith("RAW 239.5") and rows[-5:] == [IDENTITY, "ok", LOCKS, "ok", ROOM], rows)
	for _ in range(3):
		b.interrupt(b"M115\n"*48)
		check(b.transact() == [IDENTITY, "ok"]*48)
	b.interrupt(b"Q5ENTER\n", error=3)
	check(b.transact() == ["ERR LINE"])
	b.interrupt(b"X"*256+b"Q5ENTER\n")
	check(b.transact() == [])
	b.expect("M115", "ERR LINE")
	b.expect("M115", IDENTITY, "ok")
	rows = b.command("UART?")
	check(rows[0].endswith(" ERR:1 DROP:9"), rows)
	check(b.get(VTOR) == SLOTS["A"]+PREFIX and not b.erase and not b.program)
	print("PASS USART3 vector, concurrent ADC, FIFO wrap, overrun and truncated command rejection", flush=True)


def common(raw, names):
	from firmware_settings_test import number_tests, settings_tests
	number_tests()
	settings_tests(Native, raw, names)
	uart(raw, names)
	previews(raw, names)
	switches(raw, names)
	sensor_tests(raw, names)
	storage_tests(raw, names)
	commands(raw, names)
	panel_tests(raw, names)


def verify(raw, slots, names):
	from firmware_bench_test import verify as bench_tests
	common(raw, names)
	bench_tests(raw, names)


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	verify(*images(True))
