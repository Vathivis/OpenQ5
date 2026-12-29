"""Compare the visible Q5 action queue with C, using the same linked card operations."""
from collections import Counter
from contextlib import ExitStack

from unicorn import arm_const as arm

from display_action_provider import ACTION, ERROR, HEAD, TAIL, TICKS, TIMEOUT, PanelCard, mounted, released
from display_leveling import PAGE
from machine import FLASH, REGS, require
from mapped_jobs import FIRST, JOBS, MappedJobs, hook
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_complete import foreground
from sd_board_job import ControlPanel
from sd_board_mount import compare
from sd_board_resume import JOB
from sd_board_swap import card
from sd_command_service import SELECTED
from sd_files import FILE, POSITION
from sd_position import ACTIVE, MOUNTED, OFFSET
from storage_replies import MOUNT, REMOVE


class WithResources:
	"""The mapped machine already owns the flash pages for the synthetic resources."""
	def __init__(self, panel):
		self.panel = panel

	def attach(self, machine, *, original):
		require(not original)
		return self.panel.attach(machine, original=True)


def preserved(u):
	return tuple(u.reg_read(reg) for reg in (*REGS[4:12], arm.UC_ARM_REG_SP, arm.UC_ARM_REG_PRIMASK))


class Actions(MappedJobs):
	def install(self, b):
		self.frame = None
		self.pending = None
		self.events = []
		self.inherited = []
		self.attach(b.m, b.entries, (REMOVE, MOUNT), callers=("q5_menu_enqueue", "q5_poll_ui_event"))
		hook(b.m, self.stock["q5_ui_action"], self.entered, b)
		for site in ACTION:
			hook(b.m, FLASH+JOBS[site][0]+4, self.returned, site)
		hook(b.m, FLASH+0x5120a, self.joined, b)

	def entered(self, u, pc, width, b):
		# The original poll tail-calls with R4 inherited. Neither of
		# these two IDs uses a delta. Never route other edits here.
		require(self.frame is None and self.pending is None)
		require(u.reg_read(REGS[0]) == 0x2000bea0 and u.reg_read(REGS[1]) in ACTION.values())
		self.pending = u.reg_read(REGS[1])
		self.inherited.append(u.reg_read(REGS[4]))

	def invoke(self, u, pc, width, site):
		require(self.pending == ACTION[site] and self.frame is None)
		self.frame = site, preserved(u)
		super().invoke(u, pc, width, site)

	def returned(self, u, pc, width, site):
		require(self.frame == (site, preserved(u)) and u.reg_read(REGS[0]) == 1)
		self.frame = None

	def joined(self, u, pc, width, b):
		require(self.pending is not None and self.frame is None)
		self.events.append((self.pending, b.m.read(TICKS), b.m.read(TIMEOUT)))
		self.pending = None


def start(stack, sections, entries, panel, route, volume):
	boards = []
	for mapped in (True, False):
		b = PanelCard(sections, dict(entries), bytes(2048), False)
		if mapped:
			route.install(b)
		b.connect(stack, WithResources(panel) if mapped else panel, volume, dict(volume.blocks), False)
		if mapped:
			for start, end in ((0x2a4e6, 0x2a4ec), (0x2d6ac, 0x2d728), (0x4f5e8, 0x51220)):
				require(b.u.mem_read(FLASH+start, end-start) == route.body[start-FIRST:end-FIRST])
		b.start(0x5c)
		mounted(b)
		b.check()
		boards.append(b)
	compare(boards, "UI reset")
	return boards


def step(boards, route, site=None, failed=False):
	a, b = boards
	previous = len(route.events)
	for unit in boards:
		unit.interrupt("systick_irq")
		if site is not None:
			unit.call("menu_enqueue", (ACTION.get(site, -1),))
	old = a.m.read(TIMEOUT)
	foreground(boards, site)
	require(a.commands == b.commands and a.operations == b.operations and a.served == b.served)
	require(a.chip.access == b.chip.access and route.frame is None and route.pending is None)
	if site in ACTION:
		tick = a.m.read(TICKS)
		require(a.operations[previous:] == [(site, a.m.read(HEAD, 1), tick, old)])
		require(route.events[previous:] == [(ACTION[site], tick, old)])
		require(a.m.read(TIMEOUT) == (tick+30000) & 0xffffffff)
	else:
		require(len(a.operations) == len(route.events) == previous and a.m.read(TIMEOUT) == old)
	require(a.uart[-1].count(ERROR) == int(failed), site, a.uart[-1])
	for unit in boards:
		unit.check()


def overflow(boards, route):
	# A 20-slot queue holds 19 items. A full insertion advances the
	# head before the poll can see the oldest request. The replacement
	# items are all the -1 sentinel, so no card operation may follow.
	for action in ACTION.values():
		for unit in boards:
			m = unit.m
			start, deadline = m.read(HEAD, 1), m.read(TIMEOUT)
			require(start == m.read(TAIL, 1))
			unit.call("menu_enqueue", (action,))
			for _ in range(19):
				unit.call("menu_enqueue", (-1,))
			require(m.read(HEAD, 1) == (start+1) % 20 and m.read(TAIL, 1) == start)
			for _ in range(20):
				unit.call("poll_ui_event", (0x200028b5,))
			require(m.read(HEAD, 1) == start and m.read(TIMEOUT) == deadline)
			require(not unit.operations and not route.events)
		compare(boards, ("overwritten action", action))


def run(boards, route):
	a, b = boards
	m = a.m
	overflow(boards, route)
	step(boards, route)
	step(boards, route, -1)
	for unit in boards:
		unit.send(b"M23 PRINT.GCO\n")
	compare(boards, "idle reader")
	before = bytes(a.u.mem_read(FILE, 0x228)), len(a.disk.transfers)
	step(boards, route, MOUNT)
	require(before == (bytes(a.u.mem_read(FILE, 0x228)), len(a.disk.transfers)))
	require(m.string(SELECTED) == JOB and m.read(FILE) == m.read(LOCKS) == VOLUME)
	for _ in range(2):
		step(boards, route, REMOVE)
		released(a)
	for unit in boards:
		unit.disk.blocks[0] = bytes(512)
	step(boards, route, MOUNT, failed=True)
	require(not m.read(FILE+MOUNTED, 1) and m.read(VOLUMES+4) == VOLUME and not m.read(VOLUME, 1))
	require(a.disk.transfers[-1] == (False, 0, 1, False))
	for unit in boards:
		unit.disk.blocks[0] = unit.volume.blocks[0]
	step(boards, route, MOUNT)
	mounted(a)
	for cmd in (b"M23 PRINT.GCO\n", b"M24\n"):
		for unit in boards:
			unit.send(cmd)
		compare(boards, cmd)
	require(m.read(PAGE, 1) == 3 and m.read(FILE+ACTIVE, 1) and not m.read(POSITION))
	step(boards, route, MOUNT, failed=True)
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(FILE+ACTIVE, 1))
	require(m.read(POSITION) == m.read(FILE+OFFSET) == 5 and b"X:" in a.uart[-1])
	step(boards, route, REMOVE)
	released(a)
	require(m.read(POSITION) == 10 and b"X:" in a.uart[-1])
	step(boards, route)
	require(not a.uart[-1] and m.read(HEAD, 1) == m.read(TAIL, 1))
	require(a.disk.blocks == a.volume.blocks and not any(op[0] for op in a.disk.transfers))
	require(len(route.inherited) == 7)
	return Counter(boots=2, mounts=4, releases=3, refusals=2, reports=2, dropped=2)


def verify(sections, entries, raw, offsets):
	route = Actions(raw, offsets)
	panel = ControlPanel(sections, entries)
	total = Counter()
	for k in (1000, 5000, 90000):
		v = card(b"M114\nM114\nM115\n", clusters=k)
		with ExitStack() as stack:
			total.update(run(start(stack, sections, entries, panel, route, v), route))
	require(route.calls == {REMOVE: total["releases"], MOUNT: total["mounts"]})
	return dict(total)
