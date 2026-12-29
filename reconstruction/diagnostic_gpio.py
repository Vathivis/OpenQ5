"""Check the actuator pins, clock gates and fault loop on the linked diagnostic."""
import unicorn as uc
from unicorn import arm_const as arm

from diagnostic_f103 import ORIGIN, check

A, B, C, D, E = 0x40010800, 0x40010c00, 0x40011000, 0x40011400, 0x40011800
MAPR, RCC = 0x40010004, 0x40021000
HEATERS = ((C, 3, 0), (A, 0, 0))
ENABLES = ((E, 4, 1), (E, 1, 1), (B, 8, 1), (B, 3, 1))
STEPS = ((E, 3, 0), (E, 0, 0), (B, 5, 0), (D, 6, 0))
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
			check(value in (0, 5), "SysTick interrupt")
		elif addr == MAPR:
			check(value == 2 << 24 and self.held((B, 3, 1)), "PB3 released too soon")
			self.remapped = True
		elif A <= addr <= E+16:
			for output in OUTPUTS:
				port, pin, high = output
				control, shift = field(port, pin)
				if addr == port+16 and value & (0x10001 << pin):
					check(value & (0x10001 << pin) == (1 if high else 65536) << pin,
						"Active latch write", hex(port), pin)
				elif addr == control and (value ^ self.board.get(control)) & (15 << shift):
					check((value >> shift) & 15 == 2 and (self.board.get(port+12) >> pin) & 1 == high,
						"Drive before inactive preload", hex(port), pin)
				else:
					continue
				if output in STEPS:
					check(self.remapped and all(map(self.held, ENABLES)), "Step before driver inhibit")


def tests(board, raw, names):
	class Failure(board):
		def __init__(self):
			super().__init__(raw, names)
			self.lock = self.missed = None
			self.faults = self.retries = 0
			for name in ("diag_fault", "diag_inhibit"):
				pc = names[name] & ~1
				self.u.hook_add(uc.UC_HOOK_CODE, self.observe, begin=pc, end=pc)

		def observe(self, u, pc, width, _):
			if pc == names["diag_fault"] & ~1:
				self.faults += 1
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

		def expect_stop(self):
			self.tx.clear()
			start = self.u.reg_read(arm.UC_ARM_REG_PC) | 1 if self.started else self.start
			self.u.emu_start(start, 0, count=1500000)
			check(self.faults == 1 and self.retries == 3 and not self.tx, "Expected silent fault retries")
			check(self.get(0xe000ed08) == ORIGIN and self.u.reg_read(arm.UC_ARM_REG_PRIMASK) == 1)
			check(self.get(RCC+0x14) == 0x14 and self.get(RCC+0x18) == 0x7d and not self.get(RCC+0x1c))
			check(not self.card.starts)

	for output in OUTPUTS:
		port, pin, high = output
		b = Failure()
		b.lock = field(port, pin)
		b.expect_stop()
		if output == (B, 3, 1):
			check(not b.guard.remapped)
		b = Failure()
		b.force_wrong(*output)
		b.missed = output
		b.expect_stop()
		addr, shift = field(port, pin)
		check(b.get(addr) >> shift & 15 == 4, "Bad preload became an output")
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
	return dict(protected_pins=len(OUTPUTS), locked_modes=len(OUTPUTS), missed_preloads=len(OUTPUTS),
		idle_changes=len(OUTPUTS), clock_timeouts=2, completed_retries=2)
