"""Follow the linked SD receiver through card recovery or its external request."""
from collections import deque
from contextlib import contextmanager
from itertools import product

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
import unicorn as uc
from unicorn import arm_const as arm

from machine import EXIT, FLASH, REGS, SP, require
from sd_blocks import LOCKS
from sd_card import INDEX, RESP, STATUS
from sd_files import FILE, POSITION
from sd_init import Card, command_list
from sd_media import Register
from sd_open import CFG, close, opened
from sd_position import ACTIVE, OFFSET
from sd_power import OK
from sd_reads import DMA
from sd_reopen import SELECTED
from sd_resume_link import GOOD, MOVE, OUTPUTS, TRAILER, prepare
from sd_scan import HEAD, PENDING, SLOT
from sd_streams import seek

SITE = 0x28ed2
SERVICES = ("idle_service", "touch_map", "gui_pump", "poll_ui_event")


def same_request(pair, sites):
	"""Read the application BLs only. Compare destinations as opaque identifiers."""
	md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
	identifiers = set()
	for site in sites:
		require(site >= 0x8000)
		pc = FLASH+site
		insn, = md.disasm_lite(bytes(pair.original.cpu.mem_read(pc, 4)), pc)
		require(insn[1:3] == (4, "bl"))
		identifiers.add(int(insn[3][1:], 0))
	require(len(identifiers) == 1 and FLASH <= next(iter(identifiers)) < FLASH+0x8000)


@contextmanager
def boundary(pair):
	seen = []
	m = pair.original

	def stop(cpu, pc, size, data):
		require(size == 4 and cpu.reg_read(REGS[0]) == FILE and cpu.reg_read(REGS[6]) == FILE)
		require(cpu.reg_read(arm.UC_ARM_REG_SP) == SP-48 and m.read(SP-4) == EXIT | 1)
		seen.append((m.read(FILE+OFFSET), m.read(POSITION), m.read(HEAD+2, 1)))
		# Compare the caller state at this BL against the partial C return.
		# Do not execute the request or the instruction following it.
		for i in range(7):
			cpu.reg_write(REGS[4+i], m.read(SP-32+4*i))
		cpu.reg_write(arm.UC_ARM_REG_SP, SP)
		cpu.reg_write(arm.UC_ARM_REG_PC, EXIT | 1)

	pc = FLASH+SITE
	hook = m.cpu.hook_add(uc.UC_HOOK_CODE, stop, None, pc, pc)
	try:
		with pair.intercept(*SERVICES, *OUTPUTS):
			yield seen
	finally:
		m.cpu.hook_del(hook)


class Media:
	"""The same card answers a new identification sequence at each power-on."""
	def __init__(self, disk, failure, sector):
		self.disk = disk
		self.failure = failure
		self.sector = sector
		self.starts = 0
		self.hits = 0
		self.replies = {}
		self.card = Card(disk.kind)
		self.card.identify()
		self.card.select()
		self.card.wide()

	def begin(self, cpu, pc, size, data):
		require(not any(self.replies.values()) and self.starts < 2)
		self.starts += 1
		self.replies = {a: deque(values) for a, values in self.card.ports.items()}

	def answer(self, addr):
		if self.replies.get(addr):
			return self.replies[addr].popleft()
		if addr == INDEX:
			return self.disk.index()
		require(addr in (STATUS, RESP), hex(addr))
		return OK if addr == STATUS else 0x900

	def transfer(self):
		disk = self.disk
		disk.fail = None
		if self.failure != "byte" and (not self.starts or self.failure == "persistent"):
			disk.fail = (False, self.sector)
		result = disk.transfer()
		_, sector, _, failed = disk.transfers[-1]
		if failed:
			self.hits += 1
		if (self.failure == "cancel" and failed) or (
				self.failure == "cancel_retry" and self.starts and sector == self.sector):
			disk.m.write(FILE+ACTIVE, 0, 1)
		return result

	def attach(self, pair):
		disk = self.disk
		key = "q5_sd_init"
		pc = FLASH+pair.offsets[key] if disk.m is pair.original else pair.entries[key]
		for addr in self.card.ports:
			disk.m.inputs[addr] = Register(lambda addr=addr: self.answer(addr))
		disk.m.inputs[DMA] = Register(self.transfer)
		return disk.m.cpu.hook_add(uc.UC_HOOK_CODE, self.begin, None, pc, pc)


def receive(pair, session, state, sector):
	def service(name):
		def action(m, *_):
			m.events.append((name, m.read(FILE+OFFSET), m.read(POSITION), m.read(HEAD+2, 1)))
		return action

	for name in SERVICES:
		pair.mock(name, service(name))
	cards = [Media(disk, state, sector) for disk in session.media]
	hooks = []
	try:
		for card in cards:
			hooks.append((card.disk.m.cpu, card.attach(pair)))
		pair.call("receive_commands", limit=4000000)
	finally:
		for cpu, hook in hooks:
			cpu.hook_del(hook)
			cpu.ctl_flush_tb()
	for card in cards:
		require(not any(card.replies.values()))
		require(card.starts == (0 if state == "cancel" else 2))
		require(card.hits == (0 if state == "byte" else 2 if state == "persistent" else 1))
		cmds = command_list(card.disk.m.events)
		identify = card.card.commands
		require(sum(cmds[i:i+len(identify)] == identify for i in range(len(cmds))) == card.starts)


def check(pair, seen, clusters, kind, start, state):
	lines = (b"\xff" if state == "byte" else b"")+MOVE+TRAILER*2
	session, job, _ = prepare(pair, clusters, kind, 2, start, lines, recovery=False)
	m = pair.original
	require(session.call(opened) == 0)
	cluster = m.read(FILE+16)
	sector = session.data+(cluster-2)*2+int(start != 0)
	session.call(seek, start)
	pair.write(SELECTED, (b"1:/MISSING.GCO" if state == "absent" else CFG)+b"\0")
	pair.write(FILE+0x45c, len(job))
	pair.write(FILE+OFFSET, start)
	pair.write(FILE+ACTIVE, 1, 1)
	seen.clear()
	session.call(receive, session, state, sector)
	log = [e for e in m.events if e[0] in SERVICES]
	if state in ("byte", "persistent", "absent"):
		require(len(seen) == 1 and [e[0] for e in log] == list(SERVICES))
		require(all(e[1:] == seen[0] for e in log))
		require(seen[0][0] == start and not m.read(PENDING, 1))
		require(bool(m.read(LOCKS)) == (state != "absent"))
	else:
		require(not seen and not log)
		if state == "once":
			require(m.read(PENDING, 1) == 1 and m.read(SLOT+8, 2) == 1)
			require(tuple(m.read(SLOT+i) for i in (12, 16, 24)) == GOOD)
			# The receiver retries at the start of the command. It keeps
			# the bytes already consumed in its separate position counter.
			require(m.read(POSITION) == start+len(MOVE)+1)
			require(m.read(FILE+OFFSET) == m.read(POSITION)+(512-start if start else 0))
		else:
			require(not m.read(FILE+ACTIVE, 1) and not m.read(PENDING, 1))
			require(not m.read(HEAD+2, 2))
	if m.read(FILE):
		session.call(close)
	require(not m.read(LOCKS))


def verify(pair):
	same_request(pair, (0x10478, SITE))
	with boundary(pair) as seen:
		for clusters, kind, state in product((1000, 5000, 90000), (0, 1, 2),
				("once", "cancel", "cancel_retry", "absent", "byte", "persistent")):
			check(pair, seen, clusters, kind, 0, state)
			if state in ("once", "cancel"):
				for start in (497, 507, 511):
					check(pair, seen, clusters, kind, start, state)
