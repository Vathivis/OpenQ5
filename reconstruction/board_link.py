"""Run from the reset vector to the UART loop with explicit service responses."""
from collections import Counter
from contextvars import ContextVar
from hashlib import sha256
import json
from io import BytesIO
from pathlib import Path
from random import Random
from struct import pack, unpack_from

from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

import build
from boot_check import check_vectors
from machine import EXIT, FLASH, Machine, REGS, SRAM, difference, require
from platform_test import inputs, VTOR
from reports import output
from sd_files import FILE
from sd_init import Card, command_list
from settings import MIRROR
from thermal_adc_test import setup
from transfer import DATA as SPI_DATA, STATUS as SPI_STATUS
from uart import CONSOLE, USART1, USART3
from thermal_startup_motion_test import Clock, IRQS, TIM2, TIM4, SYSTICK, ROOM
import thermal_linked_motion_test as link
import thermal_pwm_test as pwm

# End of the zero-initialized RAM range. At the reset stack location
# the formatter can use bytes below the isolated call harness's stack.
GLOBALS_SIZE = 0xce8c
REFERENCE = Path(__file__).with_name("board_reference.tsv")
CONSTRUCTOR, CONFIG_FILE, PRINT_SETUP, PRINT_POLL = range(1, 5)
STOPS = {0x72fbe: CONSTRUCTOR, 0x3f6f8: CONFIG_FILE, 0x16ad4: PRINT_SETUP, 0x10478: PRINT_POLL}
PANEL = ("gui_init", "screen_image", "menu_01")
RESET_COUNTS = ContextVar("reset_counts", default=None)


class Board:
	executable = "compare.elf"
	vector_base = FLASH
	devices = (*PANEL, "spi_read", "nv_read", "nv_write")
	limits = dict(count=6500000)

	def __init__(self, sections, entries, image, delta, raw=None):
		self.delta = delta
		self.original = raw is not None
		self.m = Machine({FLASH+0x8000: raw[0x8000:]} if self.original else sections, {})
		self.u = self.m.cpu
		self.entries = entries
		self.visits = Counter()
		self.interrupts = Counter()
		self.eeprom = bytearray(image)
		self.stages = []
		self.stack = None
		self.clock_reads = 0
		self.calls = Counter()
		self.paused = False
		self.uart = []
		if self.original:
			self.vectors = unpack_from("<II", raw)
			for offset, stage in STOPS.items():
				self.at(FLASH+offset, self.stop, stage)
		else:
			elf = ELFFile(BytesIO((build.OUT/self.executable).read_bytes()))
			self.vectors = check_vectors(self.m, entries, None, None, elf)
			self.at(build.symbols(elf)["openq5_resume"] & ~1, self.linked_call)
		self.at(entries["q5_main"], self.prepare)
		self.at(entries["q5_tick_count"], self.wait_clock)
		self.timer_pending = False
		self.restarting = False
		for name in self.devices:
			self.at(entries["q5_"+name], self.device, name)
		if not self.original:
			self.code = {pc: key for key, pc in entries.items() if key[3:] not in self.devices}
			self.trace_entries()

	def trace_entries(self):
		self.u.hook_add(uc.UC_HOOK_BLOCK, self.visit, None, build.CODE, build.IMPORTS-1)

	def visit(self, u, pc, size, data):
		if name := self.code.get(pc):
			self.visits[name] += 1

	def at(self, address, callback, user=None):
		self.u.hook_add(uc.UC_HOOK_CODE, callback, user, address, address)

	def prepare(self, u, pc, size, data):
		require(self.stages == [CONSTRUCTOR] and not any(self.m.inputs.values()))
		require(self.m.read(CONSOLE+20) == USART3 and self.m.read(CONSOLE+16) == 0x2000b9c4)
		self.m.inputs.clear()
		setup(self.m, 2, 1)
		self.card = Card(2)
		self.card.identify()
		self.card.select()
		self.card.wide()
		self.card.feed(self.m)
		self.start_spi()
		self.m.write(USART3, 0x80)
		self.m.write(USART1, 0x80)
		self.m.write(0x40010808, 0x14)  # PA2 and PA4 high
		self.m.write(0x40021004, 0x1d040a)  # PLL selected and ready

	def start_spi(self):
		self.m.feed(SPI_STATUS, [2, 1])
		self.m.feed(SPI_DATA, [0x5a])

	def ready_spi(self):
		for port in (SPI_STATUS, SPI_DATA):
			require(not self.m.inputs.pop(port))
		self.m.write(SPI_STATUS, 3)

	def wait_clock(self, u, pc, size, data):
		# The wireless module polls the clock until 500 ms have elapsed.
		if len(self.stages) != PRINT_SETUP:
			return
		if self.restarting:
			self.restarting = False
		elif self.clock_reads:
			self.timer_pending = True
			u.emu_stop()
		else:
			self.clock_reads = 1

	def device(self, u, pc, size, name):
		a, b, c = (u.reg_read(reg) for reg in REGS[:3])
		self.calls[name] += 1
		result = 0
		if name == "nv_read" or name == "nv_write":
			require(c in (1, 2, 4, 256) and 0 <= a <= 2048-c, name, a, c)
			if name == "nv_read":
				self.m.write(b, bytes(self.eeprom[a:a+c]))
			else:
				self.eeprom[a:a+c] = u.mem_read(b, c)
			event = (name, a, bytes(self.eeprom[a:a+c]))
		elif name == "spi_read":
			require((b, c) in ((0x600000, 4), (0, 4), (0x104e, 1)))
			self.m.write(a, 0xaa558761 if b == 0 else 0, c)
			event = (name, b, c)
		else:
			require(name in PANEL)
			event = (name,)
		self.m.events.append(event)
		u.reg_write(REGS[0], result)
		u.reg_write(arm.UC_ARM_REG_PC, u.reg_read(arm.UC_ARM_REG_LR))

	def linked_call(self, u, pc, size, stage):
		self.stop(u, pc, size, stage)

	def configuration(self):
		# One explicit configuration input selects the Q5 motion path.
		if self.delta:
			self.m.write(0x2000a44c, 3, 1)

	def stop(self, u, pc, size, stage):
		if self.original:
			if stage == CONSTRUCTOR and u.reg_read(REGS[4]) != FLASH+0x730f8:
				return
			require(size == (2 if stage == CONSTRUCTOR else 4))
			self.m.boundary_hits[pc-FLASH] += 1
			state = 0 if stage == CONSTRUCTOR else u.reg_read(REGS[0])
			self.resume = (pc+size) | 1
		else:
			stage, state = u.reg_read(REGS[0]), u.reg_read(REGS[1])
			self.resume = u.reg_read(arm.UC_ARM_REG_LR)
		require(stage == min(len(self.stages)+1, PRINT_POLL), "Service order", self.stages, stage)
		require(state == (0 if stage == CONSTRUCTOR else FILE), "Service argument", stage, hex(state))
		if stage == CONFIG_FILE:
			self.ready_spi()
			self.configuration()
		self.stages.append(stage)
		self.m.events.append(("boundary", stage, state))
		if stage == PRINT_POLL:
			sp = u.reg_read(arm.UC_ARM_REG_SP)
			require(self.stack in (None, sp), "Main loop grew the stack")
			self.stack = sp
			self.paused = True
			u.emu_stop()
		else:
			self.respond()

	def respond(self):
		# Both machines resume the mapped code after the same input.
		# No external service implementation is mapped or executed.
		if not self.original:
			self.u.reg_write(REGS[0], 1)
		self.u.reg_write(arm.UC_ARM_REG_PC, self.resume)

	def run_to_poll(self, start):
		self.paused = False
		try:
			self.u.emu_start(start, 0, **self.limits)
			while self.timer_pending:
				require(self.clock_reads <= 2)
				self.timer_pending = False
				for _ in range(250):
					self.interrupt("systick_irq")
				self.clock_reads += 1
				self.restarting = True
				self.u.emu_start(self.entries["q5_tick_count"] | 1, 0, **self.limits)
		except uc.UcError as error:
			raise AssertionError("Board stopped", hex(self.u.reg_read(arm.UC_ARM_REG_PC)), self.stages) from error
		require(self.paused and not any(self.m.inputs.values()), "Missing poll or peripheral reads",
			hex(self.u.reg_read(arm.UC_ARM_REG_PC)))
		self.uart.append(output(self.m))

	def start(self, fill):
		self.m.write(SRAM, bytes([fill])*65536)
		inputs(self.m, Random(0x72bbc), 0, 1, 1)
		self.u.reg_write(arm.UC_ARM_REG_SP, self.vectors[0])
		self.run_to_poll(self.vectors[1])
		require(self.m.read(VTOR) == self.vector_base)
		require(self.m.cpu.mem_read(MIRROR, 2048) == self.eeprom)
		require(command_list([e for e in self.m.events if e[0] == "write"]) == self.card.commands)
		require(b"start\r\n" in self.uart[0])
		self.clock = Clock(self.m)
		self.adc_samples()
		require(self.interrupts == {"systick_irq": 500})
		require(self.m.read(0x2000a622, 1) == self.delta, "Motor geometry")
		if not self.original and (log := RESET_COUNTS.get()) is not None:
			log["runs"].append((self.visits, self.interrupts))

	def adc_samples(self):
		self.m.write(pwm.SAMPLES, pack("<4H", ROOM, 13, ROOM, 27))

	def interrupt_address(self, name):
		return self.entries["q5_"+name] | 1

	def interrupt(self, name):
		# Schedule at the foreground stop, using a distinct frame below it.
		# No exception latency or automatic register stacking is modeled.
		u = self.u
		stack = u.reg_read(arm.UC_ARM_REG_SP)
		foreground = u.context_save()
		u.reg_write(arm.UC_ARM_REG_SP, stack-32)
		u.reg_write(arm.UC_ARM_REG_LR, EXIT | 1)
		u.emu_start(self.interrupt_address(name), EXIT, count=200000)
		require(u.reg_read(arm.UC_ARM_REG_PC) == EXIT and u.reg_read(arm.UC_ARM_REG_SP) == stack-32)
		u.context_restore(foreground)
		self.interrupts[name] += 1

	def advance(self):
		# Run the three timer handlers in deadline order between serial
		# commands. The next reload value comes from the actual timer bank.
		while self.m.read(link.motor.COUNT):
			base = self.clock.first()
			if base != SYSTICK:
				self.m.write(base + 16, 1, 2)
			self.interrupt(IRQS[base])
			self.clock.advance(self.m, base)
			require(self.clock.count[TIM2] < 5000)

	def queue_serial(self, line):
		if not self.original and (log := RESET_COUNTS.get()) is not None:
			log["commands"] += line.count(b"\n")
		self.m.events.clear()
		queue = self.m.read(CONSOLE+16)
		for byte in line:
			self.m.write(USART3, 0xa0, 2)
			self.m.write(USART3+4, byte, 2)
			self.interrupt("usart3_irq")
		self.m.write(USART3, 0x80, 2)
		require((self.m.read(queue+96)-self.m.read(queue+100)) % 96 == len(line))
		return queue

	def send(self, line):
		queue = self.queue_serial(line)
		self.respond()
		self.run_to_poll(self.resume)
		self.advance()
		require(self.m.read(queue+96) == self.m.read(queue+100) and b"ok" in self.uart[-1],
			"Missing response", line, self.uart[-1])


def compare(boards, label):
	if len(boards) == 2:
		old, new = boards
		require(old.stages == new.stages and old.calls == new.calls, "Requests", label)
		require(old.eeprom == new.eeprom, "EEPROM", label, difference(old.eeprom, new.eeprom))
		if old.m.events != new.m.events:
			raise AssertionError("IO", label, *difference(old.m.events, new.m.events))
		a, b = (s.u.mem_read(SRAM, GLOBALS_SIZE) for s in boards)
		if a != b:
			i, left, right = difference(a, b)
			raise AssertionError("RAM", label, hex(SRAM+i), left, right)
		require(old.interrupts == new.interrupts, label, old.interrupts, new.interrupts)


def fingerprint(board):
	# A fixed-size RAM region and EEPROM precede the variable-length event log.
	digest = sha256(board.u.mem_read(SRAM, GLOBALS_SIZE))
	digest.update(board.eeprom)
	digest.update(json.dumps([board.m.events, board.interrupts], default=bytes.hex,
		sort_keys=True, separators=(",", ":")).encode("ascii"))
	return digest.hexdigest()


COMMANDS = (
	b"M115", b"M114", b"G90", b"G92 X1.25 Y-2.5 Z4", b"M114", b"M105", b"M106 S84", b"M107",
	b"M220 S91", b"M221 S103", b"G91", b"M114", b"G90", b"M82", b"M114", b"M115", b"M105",
	b"M106 S128", b"M107", b"G92 X40 Y40 Z5", b"G1 X41 Y42 Z6 F1500", b"M400", b"M114",
)


def verify(sections, entries, raw=None, offsets=None, update=False):
	require(not update or raw is not None, "A stock comparison is required to update board results")
	rows = ["Profile\tStart\tInput\tState and events (SHA-256)"]
	visits, interrupts = Counter(), Counter()
	starts = 0
	for delta in (False, True):
		profile = "delta" if delta else "cartesian"
		image = bytes(2048)
		for stage, fill in (("blank", 0x5a), ("restart", 0xff)):
			candidate = Board(sections, entries, image, delta)
			boards = [candidate]
			if raw is not None:
				stock = {name: FLASH+off for name, off in offsets.items()}
				boards.insert(0, Board(None, stock, image, delta, raw))
			for board in boards:
				board.start(fill)
				expected_writes = 335 if delta else 301
				require(board.calls["nv_write"] == (0 if stage == "restart" else expected_writes))
			compare(boards, "boot")
			rows.append(f"{profile}\t{stage}\treset\t{fingerprint(boards[0])}")
			for line in COMMANDS:
				for board in boards:
					board.send(line+b"\n")
				compare(boards, line)
				rows.append(f"{profile}\t{stage}\t{line.decode()}\t{fingerprint(boards[0])}")
			require(b"X:1.25 Y:-2.50 Z:4.000" in candidate.uart[5])
			require(b"X:41.00 Y:42.00 Z:6.000" in candidate.uart[-1])
			require(candidate.interrupts["usart3_irq"] == sum(len(c)+1 for c in COMMANDS))
			require(candidate.clock.count[TIM2] and candidate.clock.count[TIM4])
			visits.update(candidate.visits)
			interrupts.update(candidate.interrupts)
			image = bytes(candidate.eeprom)
			starts += 1
	if update:
		REFERENCE.write_text("\n".join(rows)+"\n", encoding="utf-8", newline="\n")
	else:
		saved = REFERENCE.read_text(encoding="utf-8").splitlines()
		require(rows == saved, "Board results changed", difference(saved, rows))
	return dict(starts=starts, commands=len(COMMANDS)*starts, interrupts=interrupts, visits=visits)
