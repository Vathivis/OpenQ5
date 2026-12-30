"""Run supervised DEV-03 requests on the linked ARM program and modeled pins.

No serial port, board access, job files or vendor firmware. The ordinary
diagnostic guard is unchanged and remains active outside each test window.
"""
from struct import pack_into
from unicorn import arm_const as arm

from diagnostic_f103 import check
from diagnostic_gpio import A, B, C, D, E, RCC, Guard
from diagnostic_test import USART
from firmware_f103 import OUT
from firmware_settings_test import ReadOnlyBus
from firmware_test import Native, profile
from usb_f103 import PREFIX

KEY, DIVIDER, RELOAD, UPDATING = range(0x40003000, 0x40003010, 4)
WATCHDOG = [(KEY, 0xcccc), (KEY, 0x5555), (DIVIDER, 2), (RELOAD, 3599), (KEY, 0xaaaa), (KEY, 0)]
COUNTER = 0xe000e018
PRESSED = (201+round(178*3639/239), 3924-round(240*3572/319))
CANCEL = (PRESSED[0], 3924-round(70*3572/319))


class BenchGuard(Guard):
	def write(self, addr, value):
		b = self.board
		if addr == RCC+0x14 and value == 20:
			b.window = False
		if b.window:
			check(b.authorized and b.watch == WATCHDOG)
			if b.which == "LOWER":
				# The only changes to direction modes select push-pull
				# with the latch already low and all drives still off.
				if addr in (E, B, B+4):
					pin = {E: 2, B: 4, B+4: 9}[addr]
					shift = 4*(pin%8)
					mask = 15 << shift
					check(value == (b.get(addr) & ~mask) | (2 << shift))
					self.check_idle()
					check(not b.get((E if addr == E else B)+12) & 1 << pin)
					b.directions.add((addr, pin))
					return
				if addr in (E+16, B+16):
					pair = addr-16, value
					if pair in ((E, 4 << 16), (B, 528 << 16)):
						self.check_idle()
						return
					check(len(b.directions) == 3)
					if pair in ((E, 18 << 16), (B, 256 << 16)):
						b.enabled.append(pair)
						return
					check(b.enabled == [(E, 18 << 16), (B, 256 << 16)])
					pulses = [(E, 9), (B, 32), (E, 9 << 16), (B, 32 << 16)]
					check(pair == pulses[len(b.edges)%4] and len(b.edges) < 4*b.step_limit)
					check(not b.contacts and not b.broken and b.clock-b.ping <= 200000)
					b.edges.append(pair)
					return
			elif b.which in ("NOZZLE", "BED"):
				port, bit = (C, 8) if b.which == "NOZZLE" else (A, 1)
				if addr == port+16 and value in (bit, bit << 16):
					check(value == (bit if not b.heat else bit << 16) and len(b.heat) < 2)
					b.heat.append((b.clock, port, value))
					return
		super().write(addr, value)


class Bench(Native):
	step_limit = 40
	tests = {}
	output = OUT

	def __init__(self, raw, names, which, fault=None, lcd=0x8552):
		super().__init__(raw, names, lcd)
		self.guard = BenchGuard(self)
		self.bus = ReadOnlyBus(self)
		pack_into("<hhh", self.bus.bytes, 893, 26, 18, 0)
		pack_into("<2f", self.bus.bytes, 881, 214.1, 106.9)
		pack_into("<f", self.bus.bytes, 153, 218.529)
		pack_into("<3f", self.bus.bytes, 800, 0, 0, 18.5)
		self.bus.bytes[913:925] = self.bus.bytes[933:945] = bytes(12)
		self.bus.bytes[1024:1028] = bytes(4)
		self.bus.bytes[104] = 0
		self.bus.bytes[104] = sum(self.bus.bytes[:1100]) & 255
		self.which, self.fault = which, fault
		self.phase = ""
		self.window = self.authorized = self.broken = False
		self.clock = self.ping = self.start_time = self.contacts = 0
		self.watch, self.edges, self.heat, self.enabled = [], [], [], []
		self.directions = set()
		self.pressed = self.released = 0
		self.reset_pending = False

	def time_step(self):
		if self.phase == "panel":
			self.clock += 3500
			now = self.clock
			held = 300000 < now < (540000 if self.fault == "tap" else 1600000)
			if self.fault == "stale":
				held = True
			if self.fault == "timeout":
				held = False
			xy = (CANCEL if self.fault == "cancel" else PRESSED) if held else (0, 0)
			if held:
				self.pressed += 1
			elif self.pressed:
				self.released += 1
		else:
			self.clock += 110 if self.which == "LOWER" else 3500
			xy = (0, 0)
			if self.clock-self.start_time > 80000:
				if self.fault == "touch":
					xy = CANCEL
				elif self.fault in ("switch", "probe"):
					self.contacts = 1 if self.fault == "switch" else 8
				elif self.fault == "rail":
					self.sensors.inputs[11] = 4095
				elif self.fault == "stop" and not self.broken:
					self.broken = True
					self.rx.append((ord("M"), 0))
		self.sensors.touch[0xd0], self.sensors.touch[0x90] = xy
		if self.clock-self.ping >= 50000 and self.fault != "no link" and not (
				self.phase == "run" and self.fault == "lost"):
			self.rx.append((ord("."), 0))
			self.ping = self.clock
		self.put(COUNTER, (-self.clock) & 0xffffff, 4)

	def read(self, u, access, addr, width, value, context):
		if addr in (KEY, DIVIDER, RELOAD, UPDATING, RCC+0x24, 0xe0042004):
			check(width == 4 and addr != KEY)
			if addr == UPDATING:
				self.put(addr, 3 if self.fault == "watchdog" else 0, 4)
			return
		if addr in (A+8, B+8, C+8, D+8, E+8):
			check(width == 4)
			port = addr-8
			pins = self.get(port+12)
			if port == B and self.get(B) >> 24 == 0x66:
				pins = (pins & ~0xc0) | self.bus.read()
			if port == A:
				pins &= ~0x9800
				pins |= (self.contacts & 1) << 15 | (self.contacts & 2) << 11
				pins |= int(not self.contacts & 8) << 11
			if port == C:
				pins = (pins & ~16) | (self.contacts & 4) << 2
				if self.fault == "pin":
					pins |= 8
			if port == B and self.fault == "direction" and self.directions:
				pins |= 16
			self.put(addr, pins, 4)
			return
		if self.phase:
			if addr == COUNTER:
				self.time_step()
				return
			if addr == USART:
				self.empty = 0
		super().read(u, access, addr, width, value, context)

	def write(self, u, access, addr, width, value, context):
		if addr == RCC+0x24:
			check(self.which == "TIMER" and value == 1 << 24 and not self.watch)
			return
		if KEY <= addr <= UPDATING:
			check(width == 4 and (addr, value) == WATCHDOG[len(self.watch)])
			check(self.authorized or self.which == "TIMER")
			self.guard.check_idle()
			self.watch.append((addr, value))
			self.window = self.watch == WATCHDOG
			return
		if addr == B+16 and value & 0xc000c0:
			self.bus.output(value)
		super().write(u, access, addr, width, value, context)
		if addr == USART+4 and value == 10:
			row = bytes(self.tx).splitlines()[-1]
			if row == b"WAIT PANEL":
				check(not self.watch and not self.authorized)
				self.phase = "panel"
				if not self.fault:
					(self.output/("bench-"+self.which.lower()+".png")).write_bytes(self.panel.png())
			elif row == b"START":
				check(self.phase == "panel" and self.pressed and self.released and not self.watch)
				self.phase, self.start_time, self.authorized = "run", self.clock, True
				if not self.fault:
					(self.output/"bench-start.png").write_bytes(self.panel.png())
			elif row.startswith(b"Error:Bench blocked"):
				self.phase = ""
			elif row.endswith(b"LOCKED RESET"):
				self.guard.check_idle()
				check(self.watch and not self.window)
				self.reset_pending = True
				u.emu_stop()

	def send(self, *, budget=65000000):
		# Stop emulation on the last report before the physical watchdog
		# would reset the chip. Retain all GPIO and watchdog observations.
		u = self.u
		self.empty = 0
		self.tx.clear()
		self.rx.extend((byte, 0) for byte in ("BENCH "+self.tests.get(self.which, self.which)+"\n").encode())
		u.emu_start(u.reg_read(arm.UC_ARM_REG_PC) | 1, 0, count=budget)
		check(self.reset_pending or self.empty == 3, "Bench hung", hex(u.reg_read(arm.UC_ARM_REG_PC)))
		check(self.get(0xe000ed08) == self.protected+PREFIX and not self.keys and self.locked)
		self.guard.check_idle()
		return bytes(self.tx).decode().splitlines()


def fixture(raw, names, which, fault=None, lcd=0x8552):
	b = Bench(raw, names, which, fault, lcd).boot()
	root, _ = profile(b, b"grid=13\nrim=89\n", jobs=0)
	if fault == "update":
		b.card.sectors[root][96:107] = b"ROBIN_~1BIN"
	if fault == "profile":
		b.bus.bytes[0x6a4] = 1
	if fault == "sensor":
		b.sensors.inputs[11] = 0
	return b


def verify(raw, names):
	for size, rim, segments, ticks, ms in ((10, 0, 4182, 149898, 65931), (13, 89, 5300, 185952, 88403)):
		b = fixture(raw, names, "LOWER")
		profile(b, f"grid={size}".encode()+(b"\nrim=89" if rim else b""), jobs=0)
		b.expect("RESET?", "IWDG FLAG CLEAR", "ok")
		b.put(RCC+0x24, 1 << 29, 4)
		b.expect("RESET?", "IWDG FLAG SET", "ok")
		reply = b.transact(b"PATH?\n", budget=104000000)
		check(reply == ["CHECKING LOCKED",
			f"SIM ONLY NODES:{size*size} SEGMENTS:{segments} TICKS:{ticks} MS:{ms}",
			"COLD INPUTS OPEN SETTINGS OK SD OK", "ok"], reply)
		check(not b.watch and not b.edges and not b.heat)
	print("PASS linked Q5 route previews with 100 and 169 nodes, no watchdog start", flush=True)

	timer = fixture(raw, names, "TIMER")
	check(timer.send() == ["CHECKING LOCKED", "DONE TIMER 0 LOCKED RESET"])
	check(timer.watch == WATCHDOG and timer.reset_pending and not timer.edges and not timer.heat)
	for mode in ("LOWER", "NOZZLE", "BED"):
		b = fixture(raw, names, mode)
		reply = b.send()
		check(reply[:2] == ["CHECKING LOCKED", "WAIT PANEL"] and reply[4] == "START", reply)
		check(b.watch == WATCHDOG and b.reset_pending)
		if mode == "LOWER":
			check(reply[-1] == "DONE STEPS 40 LOCKED RESET" and len(b.edges) == 160 and not b.heat)
			check(400000 <= b.clock-b.start_time < 420000)
		else:
			check(reply[-1].startswith("DONE HEAT US ") and reply[-1].endswith(" LOCKED RESET"))
			check(not b.edges and not b.enabled and len(b.heat) == 2 and reply[2:4] == reply[5:7])
			duration = int(reply[-1].split()[3])
			limit = 400000 if mode == "NOZZLE" else 700000
			check(limit-40000 <= duration <= limit and 0 < b.heat[1][0]-b.heat[0][0] <= duration)
	print("PASS watchdog register order, explicit local hold, 40 modeled pulses per tower and separate heaters",
		flush=True)

	for fault, reason in (("no link", "CANCELLED"), ("cancel", "CANCELLED"), ("stale", "CANCELLED"),
			("tap", "CANCELLED"), ("timeout", "CANCELLED"), ("profile", "WIRING"),
			("sensor", "SENSOR"), ("update", "CHECK SD BEFORE RESET"), ("pin", "PIN OR DEBUG")):
		b = fixture(raw, names, "LOWER", fault)
		reply = b.send()
		check(reply[-1] == "Error:Bench blocked "+reason, fault, reply)
		check(not b.watch and not b.enabled and not b.heat)
		if reason == "CANCELLED":
			check(b.command("STATUS")[0].startswith("STOPPED "))
	for f in ("watchdog", "direction"):
		b = fixture(raw, names, "LOWER", f)
		check(b.send()[-1] == "ABORT STEPS 0 LOCKED RESET")
		check(not b.enabled and not b.heat and not b.edges)
	b = fixture(raw, names, "BED", lcd=0x9341)
	check(b.send()[-1] == "Error:Bench blocked BOARD" and not b.watch)
	b = fixture(raw, names, "BED")
	b.contacts = 4
	check(b.send()[-1] == "Error:Bench blocked SWITCH OR PROBE" and not b.watch)
	print("PASS missing heartbeat, stale touch, tap, cancel, expiry, setup and readback faults", flush=True)

	aborts = 0
	for mode in ("LOWER", "NOZZLE", "BED"):
		for fault in ("lost", "stop", "switch", "probe", "touch")+(("rail",) if mode != "LOWER" else ()):
			b = fixture(raw, names, mode, fault)
			reply = b.send()
			check(reply[-1].startswith("ABORT ") and reply[-1].endswith(" LOCKED RESET"), fault, reply)
			check(b.reset_pending and b.watch == WATCHDOG and b.clock-b.start_time < 250000)
			if mode == "LOWER":
				check(not b.heat and 0 < len(b.edges) < 160 and not len(b.edges)%4)
				check(reply[-1] == f"ABORT STEPS {len(b.edges)//4} LOCKED RESET")
			else:
				check(not b.enabled and not b.edges and len(b.heat) == 2)
			aborts += 1
	print(f"PASS {aborts} active aborts on heartbeat loss, serial stop, switches, probe, touch and ADC faults",
		flush=True)
