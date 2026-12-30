"""Check the actuator pins, clock gates and fault loop on the linked diagnostic."""
import unicorn as uc
from unicorn import arm_const as arm

from diagnostic_f103 import ORIGIN, check

A, B, C, D, E = 0x40010800, 0x40010c00, 0x40011000, 0x40011400, 0x40011800
MAPR, RCC = 0x40010004, 0x40021000
HEATERS = ((C, 3, 0), (A, 0, 0), (B, 0, 0))
ENABLES = ((E, 4, 1), (E, 1, 1), (B, 8, 1), (B, 3, 1), (A, 3, 1))
STEPS = ((E, 3, 0), (E, 0, 0), (B, 5, 0), (D, 6, 0), (A, 6, 0))
DIRECTIONS = ((E, 2), (B, 9), (B, 4), (D, 3), (A, 1))
OUTPUTS = HEATERS+ENABLES+STEPS
# Permit SRAM, FLITF, FSMC and SDIO on AHB. No DMA or timers.
CLOCKS = {RCC+0x14: 0x514, RCC+0x18: 0x27d, RCC+0x1c: 0x44000}
SYSTICK = 0xe000e010


def field(port, pin):
	return port+4*(pin//8), 4*(pin%8)


class Guard:
	"""Observe writes even if a later instruction would correct a transient."""
	def __init__(self, board):
		self.board = board
		self.remapped = False

	def held(self, output):
		port, pin, high = output
		addr, shift = field(port, pin)
		return (self.board.get(addr) >> shift) & 15 == 2 and (self.board.get(port+12) >> pin) & 1 == high

	def check_idle(self):
		check(self.remapped and all(map(self.held, OUTPUTS)), "Unsafe modeled output at idle")

	def write(self, addr, value):
		if addr in CLOCKS:
			check(not value & ~CLOCKS[addr], "Unexpected clock gate", hex(addr), hex(value))
		elif addr == SYSTICK:
			check(value in (0, 1), "SysTick interrupt")
			if value:
				check(self.held((B, 12, 1)) and self.held((A, 7, 1)), "SPI select active at timer start")
		elif addr == MAPR:
			check(value == 2 << 24 and self.held((B, 3, 1)), "PB3 released too soon")
			self.remapped = True
		elif addr == 0x40004804 and not self.board.tx:
			self.check_idle()
		elif A <= addr <= E+16:
			for port, pin in ((A, 15), (A, 12), (C, 4), (A, 11)):
				control, shift = field(port, pin)
				if addr == control and (value ^ self.board.get(control)) & (15 << shift):
					check((value >> shift) & 15 == 4, "Switch driven", hex(port), pin)
				if addr == port+16:
					check(not value & (0x10001 << pin), "Switch latch changed")
			for port, pin in DIRECTIONS:
				control, shift = field(port, pin)
				if addr == control:
					check(not (value ^ self.board.get(control)) & (15 << shift), "Direction mode changed")
				if addr == port+16:
					check(not value & (0x10001 << pin), "Direction latch changed")
			for output in OUTPUTS:
				port, pin, high = output
				control, shift = field(port, pin)
				if addr == port+16 and value & (0x10001 << pin):
					check(value & (0x10001 << pin) == (1 if high else 65536) << pin,
						"Active latch write", hex(port), pin)
				elif addr == control and (value ^ self.board.get(control)) & (15 << shift):
					mode = (value >> shift) & 15
					inactive = (self.board.get(port+12) >> pin) & 1 == high
					check((inactive and mode == 2) or (not inactive and mode == 4),
						"Unexpected output mode or preload", hex(port), pin, mode)
				else:
					continue
				if output in STEPS:
					check(self.remapped and all(map(self.held, ENABLES)), "Step before driver inhibit")


def tests(board, raw, names):
	class Failure(board):
		def __init__(self):
			super().__init__(raw, names)
			self.lock = self.missed = None
			self.faults = self.retries = self.releases = 0
			for name in ("diag_fault", "diag_inhibit", "diag_release_io"):
				pc = names[name] & ~1
				self.u.hook_add(uc.UC_HOOK_CODE, self.observe, begin=pc, end=pc)

		def observe(self, u, pc, width, _):
			if pc == names["diag_fault"] & ~1:
				self.faults += 1
			elif pc == names["diag_release_io"] & ~1:
				check(self.faults and self.retries, "Peripheral release before shutdown")
				self.guard.check_idle()
				self.releases += 1
			elif self.faults:
				self.retries += 1
				if self.retries == 3:
					u.emu_stop()

		def read(self, u, access, addr, width, value, context):
			if self.lock and addr == self.lock[0]:
				shift = self.lock[1]
				self.put(addr, (self.get(addr) & ~(15 << shift)) | (4 << shift), 4)
			super().read(u, access, addr, width, value, context)

		def write(self, u, access, addr, width, value, context):
			super().write(u, access, addr, width, value, context)
			if self.missed and addr == self.missed[0]+16:
				port, pin, high = self.missed
				self.force_wrong(port, pin, high)

		def force_wrong(self, port, pin, high):
			self.put(port+12, (self.get(port+12) & ~(1 << pin)) | ((1-high) << pin), 4)

		def expect_stop(self, start=None):
			self.tx.clear()
			probes = self.card.starts
			if start is None:
				start = self.u.reg_read(arm.UC_ARM_REG_PC) | 1 if self.started else self.start
			self.u.emu_start(start, 0, count=1500000)
			check(self.faults == 1 and self.retries == 3 and not self.tx, "Expected silent fault retries")
			check(self.get(0xe000ed08) == ORIGIN and self.u.reg_read(arm.UC_ARM_REG_PRIMASK) == 1)
			check(self.get(RCC+0x14) == 0x14 and self.get(RCC+0x18) == 0x7d and not self.get(RCC+0x1c))
			check(self.card.starts == probes)

		def interrupt(self, line, access, addr, occurrence):
			# Dispatch through the linked HardFault vector while a device
			# is busy. This tests the handler, not NVIC timing or stacking.
			seen = 0
			def stop(u, kind, a, width, value, context):
				nonlocal seen
				seen += 1
				if seen == occurrence:
					u.emu_stop()
			u = self.u
			self.rx.extend((byte, 0) for byte in line)
			self.empty = 0
			hook = u.hook_add(access, stop, begin=addr, end=addr)
			u.emu_start(u.reg_read(arm.UC_ARM_REG_PC) | 1, 0, count=2000000)
			u.hook_del(hook)
			check(seen == occurrence and not self.rx)
			if line == b"TOUCH?\n":
				check(self.guard.held((A, 7, 0)), "Touch not selected at interruption")
			else:
				check(self.get(0x40018000) == 3 and self.card.reading, "Inactive card")
			u.reg_write(arm.UC_ARM_REG_XPSR, (1 << 24) | 3)
			self.expect_stop(self.get(ORIGIN+12))
			check(self.releases == 2 and self.guard.held((A, 7, 1)) and self.guard.held((B, 12, 1)))
			check(self.get(C+4) & 0xf000f == 0x40004 and self.get(D) & 0xf00 == 0x400,
				"SD pins left in alternate mode")
			self.guard.check_idle()
			self.restart()

		def restart(self):
			self.started = False
			self.faults = self.retries = self.releases = 0
			self.u.reg_write(arm.UC_ARM_REG_XPSR, 1 << 24)
			check(self.exchange().startswith(b"FIRMWARE_NAME:OpenQ5 F103 "))

	# All socket pins can arrive as outputs even on a single-tool machine.
	# Check that a status report cannot hide an inherited heater or enable.
	for display in (0xffff, 0x9341):
		b = board(raw, names, display=display)
		for port, pin, off in OUTPUTS:
			addr, shift = field(port, pin)
			b.put(addr, (b.get(addr) & ~(15 << shift)) | (2 << shift), 4)
			b.put(port+12, (b.get(port+12) & ~(1 << pin)) | ((1-off) << pin), 4)
		check(b.exchange().startswith(b"FIRMWARE_NAME:OpenQ5 F103 "))
		b.card.scenario = "hc"
		check(b.exchange(b"M105\nTOUCH?\nSD?\n").endswith(b"SDHC LBA0 OK 55AA\r\nok\r\n"))
	for output in OUTPUTS:
		port, pin, high = output
		b = Failure()
		b.lock = field(port, pin)
		b.expect_stop()
		check(not b.releases)
		if output == (B, 3, 1):
			check(not b.guard.remapped)
		b = Failure()
		b.force_wrong(*output)
		b.missed = output
		b.expect_stop()
		check(not b.releases)
		addr, shift = field(port, pin)
		check(b.get(addr) >> shift & 15 == 4, "Bad preload became an output")
		for mode in (2, 11):
			# Handoff with all heaters, enables and steps active.
			# A stuck latch must not leave the MCU driving the affected pin.
			b = Failure()
			for base, bit, off in OUTPUTS:
				register, pos = field(base, bit)
				b.put(register, (b.get(register) & ~(15 << pos)) | (mode << pos), 4)
				b.force_wrong(base, bit, off)
			b.missed = output
			b.expect_stop()
			check(not b.releases and b.get(addr) >> shift & 15 == 4, "Inherited drive remained", output)
			check((b.get(port+12) >> pin) & 1 != high, "Failure was not held")
			if output in ENABLES:
				check(all(b.get(p+12) & (1 << n) for p, n, _ in STEPS), "Step changed too soon")
			b.missed = None
			b.restart()
		b = Failure()
		b.exchange()
		b.force_wrong(*output)
		b.expect_stop()
		b.guard.check_idle()
	for register, initial in ((RCC, 0x81), (RCC+4, 0xa)):
		b = Failure()
		b.put(register, initial, 4)
		b.expect_stop()
		b.guard.check_idle()
	for index in range(1, 7):
		b = Failure()
		b.exchange()
		b.interrupt(b"TOUCH?\n", uc.UC_HOOK_MEM_WRITE, 0x4000380c, index)
		b.sensors.touch.update({0xd0: 1234, 0x90: 3210})
		check(b.exchange(b"TOUCH?\n") == b"TOUCH X:1234 Y:3210\r\nok\r\n")
	for index in (1, 64, 128):
		b = Failure()
		b.exchange()
		b.card.scenario = "hc"
		b.interrupt(b"SD?\n", uc.UC_HOOK_MEM_READ, 0x40018080, index)
		check(b.get(0x40018000) == 3 and not b.get(RCC+0x14) & 0x400)
		check(b.exchange(b"SD?\n") == b"SD CHECKING LBA0\r\nSDHC LBA0 OK 55AA\r\nok\r\n")
	return dict(switch_inputs=4, protected_pins=len(OUTPUTS), unchanged_directions=len(DIRECTIONS), active_handoffs=2,
		locked_modes=len(OUTPUTS), missed_preloads=len(OUTPUTS),
		inherited_active_failures=2*len(OUTPUTS), restored_restarts=2*len(OUTPUTS),
		idle_changes=len(OUTPUTS), clock_timeouts=2, completed_retries=2,
		interrupted_touch=6, interrupted_card=3, transfer_restarts=9)
