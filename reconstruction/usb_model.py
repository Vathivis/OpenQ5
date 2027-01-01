"""Run the linked monitor and both applications with flash and UART register models."""
from struct import unpack_from
import unicorn as uc
from unicorn import arm_const as arm

from diagnostic_f103 import ORIGIN, STACK, TEXT, check
from diagnostic_test import Board, VTOR
from usb_f103 import PREFIX, SIZE, SLOTS

KEY, SR, CR, AR = 0x40022004, 0x4002200c, 0x40022010, 0x40022014
START = SLOTS["A"]
END = SLOTS["B"]+SIZE


class Machine(Board):
	allow_card_reads = False

	def __init__(self, raw, names, lcd=0xffff):
		self.busy = self.flags = self.keys = 0
		self.locked = True
		self.erase = self.program = 0
		self.failed = None
		self.protected = START
		self.dropped = set()
		self.lines = []
		super().__init__(raw.ljust(END-ORIGIN, b"\xff"), names, display=lcd)
		self.u.mem_protect(START, END-START, uc.UC_PROT_ALL)
		self.u.hook_add(uc.UC_HOOK_MEM_WRITE, self.store, begin=START, end=END-1)
		self.put(CR, 128, 4)

	def read(self, u, access, addr, width, value, context):
		if addr in (SR, CR):
			check(width == 4)
			if addr == SR:
				self.put(addr, 1 if self.busy else self.flags, 4)
				if self.busy:
					self.busy -= 1
			elif self.locked:
				self.put(addr, 128, 4)
			return
		super().read(u, access, addr, width, value, context)

	def outside_default(self, addr):
		check(START <= addr < END and not self.protected <= addr < self.protected+SIZE,
			"Attempt to modify confirmed application", hex(addr))
		self.guard.check_idle()
		check(self.u.reg_read(arm.UC_ARM_REG_PRIMASK) == 1 and not self.locked and not self.busy)

	def write(self, u, access, addr, width, value, context):
		if addr not in (KEY, SR, CR, AR):
			return super().write(u, access, addr, width, value, context)
		self.guard.check_idle()
		check(width == 4 and not self.busy and u.reg_read(arm.UC_ARM_REG_PRIMASK) == 1)
		if addr == KEY:
			check(self.locked and value == (0x45670123, 0xcdef89ab)[self.keys])
			self.keys += 1
			if self.keys == 2:
				self.keys = 0
				self.locked = self.failed == "unlock"
				if not self.locked:
					self.put(CR, 0, 4)
		elif addr == SR:
			check(value == 52)
			self.flags &= ~value
		elif addr == AR:
			self.outside_default(value)
			check(self.get(CR) == 2 and value%2048 == 0)
		else:
			check(not self.locked and value in (0, 1, 2, 66, 128), "Unexpected FPEC operation", value)
			if value == 128:
				self.locked = True
			if value == 66:
				base = self.get(AR)
				self.outside_default(base)
				check(self.get(CR) == 2 and self.get(VTOR) == ORIGIN)
				if self.failed != "erase":
					u.mem_write(base, b"\xff"*2048)
				self.erase += 1
				self.busy, self.flags = 3, 16 if self.failed == "erase" else 32

	def store(self, u, access, addr, width, value, context):
		self.outside_default(addr)
		check(width == 2 and addr%2 == 0 and self.get(CR) == 1 and self.get(addr, 2) == 65535)
		if self.get(VTOR) != ORIGIN:
			check(addr == self.get(VTOR)-PREFIX+28 and value == 0x35a5)
		self.program += 1
		self.busy, self.flags = 1, 4 if self.failed == "program" else 32

	def transact(self, data=b"", *, errors=None, budget=None):
		# Confirmation checks the old slot once and the new slot before
		# and after writing the marker. DEV-25 to DEV-26 needs just over
		# 16 million instructions. Keep explicit test limits unchanged.
		if budget is None:
			budget = 18_000_000 if data.startswith(b"!K") else 16_000_000
		start = self.u.reg_read(arm.UC_ARM_REG_PC) | 1 if self.started else self.start
		self.started = True
		self.empty = 0
		self.rx.extend((byte, (errors or {}).get(i, 0)) for i, byte in enumerate(data))
		self.tx.clear()
		self.u.emu_start(start, 0, count=budget)
		check(self.empty == 3 and not self.rx, "No idle return", hex(self.u.reg_read(arm.UC_ARM_REG_PC)))
		check(self.get(VTOR) in (ORIGIN, START+PREFIX, SLOTS["B"]+PREFIX))
		check(self.locked and not self.busy and self.u.reg_read(arm.UC_ARM_REG_PRIMASK) == 1)
		self.guard.check_idle()
		self.check_card_state()
		return bytes(self.tx).decode("ascii").splitlines()

	def check_card_state(self):
		if self.allow_card_reads:
			check(not self.card.reading and not self.get(0x40021014) & 0x400)
		else:
			check(not self.card.starts)

	def request(self, line, *, transition=False):
		self.lines.append(line)
		rows = self.transact((line+"\n").encode("ascii"))
		check(rows, "No response", line[:24])
		if line.startswith("!D") and line[2:10] in self.dropped:
			self.dropped.remove(line[2:10])
			raise TimeoutError("Lost ack")
		if line.startswith("!K") and rows == ["OK K"]:
			self.protected = self.get(VTOR)-PREFIX
		if transition:
			return rows[-1]
		if rows[-1] == "ok":
			check(len(rows) == 2)
			return rows[0]
		check(len(rows) == 1, rows)
		return rows[0]

	def cold_image(self):
		return bytes(self.u.mem_read(ORIGIN, 304))+b"\xff"*(TEXT-ORIGIN-304)+bytes(self.u.mem_read(TEXT, END-TEXT))

	def auto(self, us=1900000):
		self.elapsed = us
		return self.transact()

	def flash_snapshot(self, slot):
		return bytes(self.u.mem_read(SLOTS[slot], SIZE))
