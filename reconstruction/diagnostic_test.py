# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Execute the offline diagnostic application from its serialized vectors."""
from collections import deque
from io import BytesIO
import json
from struct import pack, pack_into, unpack_from

import unicorn as uc
from elftools.elf.elffile import ELFFile
from unicorn import arm_const as arm

from diagnostic_f103 import ORIGIN, OUT, RAM, STACK, STEM, TEXT, check, digest, inspect
import diagnostic_devices
import diagnostic_panel
import diagnostic_card
import diagnostic_gpio
import diagnostic_workflow

RCC, USART, VTOR = 0x40021000, 0x40004800, 0xe000ed08
GPIOA, GPIOB, GPIOC, GPIOD, GPIOE = (0x40010800+i*0x400 for i in range(5))
HELLO = b"FIRMWARE_NAME:OpenQ5 F103 DIAG-02 TOOLS UNVERIFIED\r\n"
STATUS = b"DIAG ONLY HEAT:LOCKED MOTION:LOCKED WRITES:OFF\r\n"
OK, REJECT, BAD = b"ok\r\n", b"Error:Diagnostic only\r\n", b"Error:Invalid line\r\n"
SYSTEM = {VTOR, 0xe000e010, 0xe000e014, 0xe000e018, 0xe000e180, 0xe000e184, 0xe000e280, 0xe000e284,
	0xe000ed04, 0xe0042004, 0x40010004}
PINS = {port+off for port in (GPIOA, GPIOB, GPIOC, GPIOD, GPIOE) for off in (0, 4, 16)}
INPUTS = {GPIOA+8, GPIOC+8, 0xe0042000}
LATCHES = {port+12 for port in (GPIOA, GPIOB, GPIOC, GPIOD, GPIOE)}
ALLOWED = SYSTEM | PINS | {RCC+i for i in range(0, 32, 4)}


def files(folder=OUT):
	report = json.loads((folder/(STEM+".json")).read_text(encoding="utf-8"))
	data = {}
	for ext in ("bin", "elf", "map"):
		data[ext] = (folder/(STEM+"."+ext)).read_bytes()
		check(digest(data[ext]) == report["sha256"][ext], "Stale file", ext)
	raw, symbols, sections = inspect(data["elf"])
	check(raw == data["bin"] and report["sections"] == sections, "ELF mismatch")
	check(report["bytes"] == len(raw) and int(report["base"], 16) == ORIGIN)
	return data["bin"], symbols


def bad_layouts(elf):
	# ELF32 offsets refer to the program header table, not named
	# sections. Moving only a physical load must also fail the check.
	phoff = unpack_from("<I", elf, 28)[0]
	entry = unpack_from("<H", elf, 42)[0]
	mutations = ((phoff+12, 0x08000000), (phoff+8, 0x08000000),
		(phoff+entry+24, 7), (phoff+2*entry+16, 1), (phoff+3*entry+16, 4))
	for offset, value in mutations:
		changed = bytearray(elf)
		pack_into("<I", changed, offset, value)
		try:
			inspect(changed)
		except ValueError:
			continue
		raise AssertionError(("Invalid load accepted", offset, value))
	return len(mutations)


class Board:
	"""The CPU sees the raw application, SRAM and modeled registers only."""
	def __init__(self, raw, names, fill=0x5c, *, tx_busy=0, display=0xffff):
		self.names = names
		self.u = u = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_MCLASS | uc.UC_MODE_THUMB)
		u.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_M3)
		u.mem_map(ORIGIN, 4096, uc.UC_PROT_READ)
		u.mem_write(ORIGIN, raw[:304])
		u.mem_map(TEXT, (len(raw)-(TEXT-ORIGIN)+4095) & ~4095, uc.UC_PROT_READ | uc.UC_PROT_EXEC)
		u.mem_write(TEXT, raw[TEXT-ORIGIN:])
		u.mem_map(RAM, 65536, uc.UC_PROT_READ | uc.UC_PROT_WRITE)
		u.mem_write(RAM, bytes([fill])*65536)
		for addr, length in ((0x40000000, 0x30000), (0xe000e000, 4096), (0xe0042000, 4096)):
			u.mem_map(addr, length, uc.UC_PROT_READ | uc.UC_PROT_WRITE)
			u.hook_add(uc.UC_HOOK_MEM_WRITE, self.write, begin=addr, end=addr+length-1)
			u.hook_add(uc.UC_HOOK_MEM_READ, self.read, begin=addr, end=addr+length-1)
		self.events = []
		self.guard = diagnostic_gpio.Guard(self)
		self.sensors = diagnostic_devices.Sensors(self)
		self.panel = diagnostic_panel.Panel(self, display)
		self.card = diagnostic_card.Card(self)
		u.mem_map(0x1ffff000, 4096, uc.UC_PROT_READ)
		u.hook_add(uc.UC_HOOK_MEM_READ, self.read, begin=0x1ffff000, end=0x1fffffff)
		self.put(0x1ffff7e0, 512, 2)
		self.put(0xe0042000, 0x10030414, 4)
		self.put(GPIOA+8, 1 << 11, 4)
		self.tick = False
		self.elapsed = 0
		self.tx = bytearray()
		self.rx = deque()
		self.empty = self.waits = 0
		self.tx_busy = tx_busy
		self.fill = fill
		self.started = False
		self.boot_sp, self.start = unpack_from("<II", raw)
		u.reg_write(arm.UC_ARM_REG_MSP, self.boot_sp)
		u.reg_write(arm.UC_ARM_REG_XPSR, 1 << 24)
		# Unicorn 2.1.4 can leave ITSTATE active after a write hook
		# on a conditional STRB in the serial receiver. Guard unused
		# RAM directly and leave legal stores uninstrumented.
		for start, stop in ((names["__bss_end"], names["__stack_limit"]), (STACK, RAM+65536)):
			u.hook_add(uc.UC_HOOK_MEM_WRITE, self.ram, begin=start, end=stop-1)
		for port in (GPIOA, GPIOB, GPIOC, GPIOD, GPIOE):
			u.mem_write(port, pack("<II", 0x44444444, 0x44444444))
		self.put(RCC, 0x83, 4)

	def get(self, address, width=4):
		return int.from_bytes(self.u.mem_read(address, width), "little")

	def put(self, address, value, width):
		self.u.mem_write(address, value.to_bytes(width, "little"))

	def ram(self, u, access, addr, width, value, _):
		raise AssertionError(("Outside BSS and stack", hex(addr), width))

	def stack_sample(self):
		start = self.names["__stack_limit"]
		return len(bytes(self.u.mem_read(start, STACK-start)).lstrip(bytes([self.fill])))

	def read(self, u, access, addr, width, value, _):
		if addr == 0xe000e018:
			check(width == 4 and self.get(0xe000e010) == 1 and self.get(0xe000e014) == 0xffffff)
			delta = self.elapsed + 50000*int(self.tick)
			self.put(addr, (self.get(addr)-delta) & 0xffffff, width)
			self.tick, self.elapsed = False, 0
		elif addr in INPUTS or addr == 0x1ffff7e0:
			check(width == (2 if addr == 0x1ffff7e0 else 4), "Wrong input width")
		elif addr == USART:
			if self.tx_busy:
				self.tx_busy -= 1
				self.waits += 1
				self.put(addr, 0, width)
			elif self.rx:
				self.put(addr, 0xa0 | self.rx[0][1], width)
			else:
				self.put(addr, 0x80, width)
				self.empty += 1
				if self.empty == 3:
					u.emu_stop()
		elif addr == USART+4:
			check(self.rx, "Unexpected UART read")
			self.put(addr, self.rx.popleft()[0], width)
		else:
			check(((addr in ALLOWED or addr in LATCHES) and width == 4) or self.sensors.read(addr, width)
				or self.card.read(addr, width),
				"Unexpected register read", hex(addr))

	def rx_interrupt(self):
		return False

	def expected_brr(self):
		return 69

	def write(self, u, access, addr, width, value, _):
		check(u.reg_read(arm.UC_ARM_REG_PRIMASK) == 1 or self.rx_interrupt(), "Interrupts enabled", hex(addr))
		self.guard.write(addr, value)
		if addr == RCC+0x10 and value & (1 << 14):
			self.sensors.reset_spi()
		if addr == USART+4:
			check(width == 2 and self.get(USART+12, 2) == (0x202c if self.rx_interrupt() else 0x200c)
				and self.get(USART+8, 2) == self.expected_brr())
			self.tx.append(value)
			self.empty = 0
			return
		check((addr in ALLOWED and width == 4) or (addr in (USART+8, USART+12) and width == 2)
			or self.sensors.write(addr, width, value) or self.card.write(addr, width, value),
			"Unexpected register write", hex(addr), width, hex(value))
		self.events.append((addr, value))
		if addr in {port+16 for port in (GPIOA, GPIOB, GPIOC, GPIOD, GPIOE)}:
			latch = (self.get(addr-4) & ~(value >> 16)) | (value & 65535)
			self.put(addr-4, latch, 4)

	def advance(self, microseconds=50000):
		check(0 < microseconds <= 0xffffff)
		self.elapsed = microseconds
		check(self.exchange() == b"" and not self.elapsed)

	def exchange(self, line=b"", *, errors=None, budget=8000000):
		start = self.u.reg_read(arm.UC_ARM_REG_PC) | 1 if self.started else self.start
		self.started = True
		self.empty = 0
		self.rx.extend((byte, (errors or {}).get(i, 0)) for i, byte in enumerate(line))
		self.tx.clear()
		self.u.emu_start(start, 0, count=budget)
		check(self.empty == 3 and not self.rx, "No idle return", hex(self.u.reg_read(arm.UC_ARM_REG_PC)))
		check(self.get(VTOR) == ORIGIN and self.u.reg_read(arm.UC_ARM_REG_PRIMASK) == 1)
		self.guard.check_idle()
		return bytes(self.tx)


def verify(board, raw, names):
	boards = []
	for fill in (0, 0x5c, 0xff):
		b = board(raw, names, fill, tx_busy=11)
		check(b.exchange() == HELLO+STATUS and b.waits == 11, "Startup output", bytes(b.tx))
		check(b.events[0] == (VTOR, ORIGIN))
		check(b.exchange(b"M11") == b"" and b.exchange(b"5\r\nSTATUS\n") == HELLO+OK+STATUS+OK)
		check(b.exchange(b"\r\n\n") == b"")
		check(b.exchange(b"M115\0\nSTATUS\n") == BAD+STATUS+OK)
		check(b.exchange(b"M115"+b" "*64+b"\nM115\n") == BAD+HELLO+OK)
		for mask in (1, 2, 4, 8):
			check(b.exchange(b"M115\r\n", errors={1: mask}) == BAD, "UART error", mask)
		reject = (b"M104 S200", b"M140 S60", b"M109 S205", b"M190 S70", b"G1 X1",
			b"G28", b"G33", b"M17", b"M42 P57 S255", b"M500", b"M206", b"M28 TEST",
			b"M24", b"M30 TEST", b"M32 TEST", b"M997", b"STATUS M104", b"M115:GO",
			b"M112", b"M81", b"STOP", b"M21", b"M29", b"SD? WRITE", b"FILES? WRITE", b"REPORT? M17")
		check(b.exchange(b"\n".join(reject)+b"\n") == REJECT*len(reject))
		check(b.exchange(b"STATUS\n") == STATUS+OK)
		boards.append(b)
	check(boards[0].events == boards[1].events == boards[2].events)
	b = board(raw, names, tx_busy=8192)
	check(b.exchange() == STATUS and b.exchange(b"M115\n") == HELLO+OK)
	return dict(boots=4, refused=3*len(reject), uart_errors=12, stack_sample=max(b.stack_sample() for b in boards))


def run_tests():
	raw, names = files()
	data = (OUT/(STEM+".elf")).read_bytes()
	elf = ELFFile(BytesIO(data))
	functions = {s["st_value"] & ~1: s.name for s in elf.get_section_by_name(".symtab").iter_symbols()
		if s["st_info"]["type"] == "STT_FUNC"}
	visited = set()
	depths = []

	class TracedBoard(Board):
		def __init__(self, *args, **kwargs):
			super().__init__(*args, **kwargs)
			for pc in functions:
				self.u.hook_add(uc.UC_HOOK_CODE, self.enter, begin=pc, end=pc)

		def enter(self, u, pc, width, context):
			sp = u.reg_read(arm.UC_ARM_REG_SP)
			check(names["__stack_limit"] <= sp <= STACK and sp % 8 == 0,
				"Invalid stack at entry", functions[pc], hex(sp))
			visited.add(pc)

		def exchange(self, *args, **kwargs):
			reply = super().exchange(*args, **kwargs)
			depths.append(self.stack_sample())
			return reply

	results = {"rejected_elf_layouts": bad_layouts(data), "console": verify(TracedBoard, raw, names)}
	for key, module in (("outputs", diagnostic_gpio), ("sensors", diagnostic_devices),
			("display", diagnostic_panel), ("card", diagnostic_card)):
		results[key] = module.tests(TracedBoard, raw, names)
	results["volumes"] = diagnostic_card.volumes(TracedBoard, raw, names)
	results["workflow"] = diagnostic_workflow.tests(TracedBoard, raw, names)
	check(visited == set(functions), "Untested entry points", [functions[pc] for pc in functions.keys()-visited])
	results["trace"] = dict(linked_functions=len(functions), visited=len(visited),
		sampled_stack_bytes=max(depths), reserved_stack_bytes=STACK-names["__stack_limit"])
	for key, result in results.items():
		print("PASS diagnostic", key, result)
	return results


if __name__ == "__main__":
	run_tests()
