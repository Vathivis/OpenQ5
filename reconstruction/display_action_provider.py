"""Exercise the UI mount and release actions with the linked C card services."""
from collections import Counter
from contextlib import ExitStack

from card_job_test import Services, running
from display_confirm import ACTIONS
from display_dispatch_test import FLAGS
from display_leveling import PAGE
from display_samples import TICKS
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_complete import foreground
from sd_board_job import ControlPanel
from sd_board_resume import JOB
from sd_board_swap import card
from sd_command_service import SELECTED
from sd_files import FILE, POSITION
from sd_position import ACTIVE, MOUNTED, OFFSET, RECORD
from sd_scan import LINE, SLOT
from storage_replies import MOUNT, REMOVE


HEAD, TAIL = ACTIONS+40, ACTIONS+41
TIMEOUT = FLAGS+4
ACTION = {REMOVE: 1016, MOUNT: 1017}
ERROR = b"Error:SD request failed\r\n"


class PanelCard(Services):
	def connect(self, *args):
		super().connect(*args)
		self.operations = []

	def stop(self, u, pc, width, stage):
		site = u.reg_read(REGS[0])
		if site not in ACTION:
			return super().stop(u, pc, width, stage)
		# Inspect the request before the service. No return value or PC change.
		require(u.reg_read(REGS[1]) == FILE)
		m = self.m
		self.operations.append((site, m.read(HEAD, 1), m.read(TICKS), m.read(TIMEOUT)))


def action(board, site, failed=False):
	m = board.m
	start = m.read(HEAD, 1)
	require(start == m.read(TAIL, 1))
	before = board.visits["q5_ui_action"]
	count = len(board.operations)
	board.interrupt("systick_irq")
	old = m.read(TIMEOUT)
	# No mapped button generated these actions. Enter the queue through
	# the compiled function while the foreground is parked at PRINT_POLL.
	board.call("menu_enqueue", (ACTION[site],))
	end = (start+1) % 20
	require(m.read(HEAD, 1) == start and m.read(TAIL, 1) == end)
	require(m.read(ACTIONS+2*start, 2) == ACTION[site])
	foreground([board], ACTION[site])
	require(board.operations[count:] == [(site, end, m.read(TICKS), old)])
	require(m.read(HEAD, 1) == m.read(TAIL, 1) == end)
	require(board.visits["q5_ui_action"] == before+1)
	require(m.read(TIMEOUT) == (m.read(TICKS)+30000) & 0xffffffff and old != m.read(TIMEOUT))
	require(board.uart[-1].count(ERROR) == int(failed), board.uart[-1])
	board.check()


def mounted(b):
	m = b.m
	require(m.read(VOLUMES+4) == VOLUME and m.read(VOLUME, 1) == b.volume.fat)
	require(m.read(FILE+MOUNTED, 1) == 1)


def released(b):
	m = b.m
	require(not m.read(VOLUMES+4) and not m.read(FILE+MOUNTED, 1))
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(LOCKS+12))
	running([b], 0, 0, 0)


def remove_running(b):
	# A foreground pass reads its line before it checks the panel queue.
	# Observe what actually reaches dispatch on the pass that closes the file.
	m = b.m
	b.send(b"M24\n")
	running([b], 1, 1, 1)
	require(m.read(PAGE, 1) == 3 and m.read(POSITION) == m.read(FILE+OFFSET) == 0)
	marker = (m.read(RECORD, 1), b.eeprom[0x44c])
	events = []

	def observe(u, pc, width, name):
		if name == "dispatch_command":
			require(u.reg_read(REGS[0]) == SLOT and m.string(LINE) == b"M114")
		events.append((name, m.read(FILE), m.read(FILE+ACTIVE, 1), m.read(POSITION), m.read(FILE+OFFSET)))

	for key in ("ui_action", "file_close", "volume_register", "dispatch_command"):
		b.at(b.entries["q5_"+key], observe, key)
	action(b, REMOVE)
	released(b)
	require(b.uart[-1].startswith(b"X:") and m.read(PAGE, 1) == 3)
	reads = b.visits["q5_file_read"]
	for _ in range(2):
		foreground([b], "after release")
		released(b)
		require(not b.uart[-1] and b.visits["q5_file_read"] == reads)
	require(events == [
		("ui_action", VOLUME, 1, 5, 5),
		("file_close", VOLUME, 0, 5, 5),
		("volume_register", 0, 0, 5, 5),
		("dispatch_command", 0, 0, 5, 5),
	], events)
	require((m.read(RECORD, 1), b.eeprom[0x44c]) == marker)
	b.check()


def exercise(b):
	m = b.m
	mounted(b)
	b.send(b"M23 PRINT.GCO\n")
	require(m.string(SELECTED) == JOB and b.opens[-1] == (JOB, 1))
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
	opened = bytes(m.cpu.mem_read(FILE, 40))
	n = len(b.disk.transfers)
	action(b, MOUNT)
	mounted(b)
	require(m.cpu.mem_read(FILE, 40) == opened and m.read(LOCKS) == VOLUME)
	require(m.read(LOCKS+10, 2) == 1 and len(b.disk.transfers) == n)
	action(b, REMOVE)
	released(b)
	action(b, REMOVE)
	released(b)
	# Present an invalid sector 0 at the next mount. The caller must
	# still complete its timer update when the provider reports failure.
	b.disk.blocks[0] = bytes(512)
	n = len(b.disk.transfers)
	action(b, MOUNT, failed=True)
	require(not m.read(FILE+MOUNTED, 1) and not m.read(FILE) and not m.read(LOCKS))
	require(m.read(VOLUMES+4) == VOLUME and not m.read(VOLUME, 1))
	require(b.disk.transfers[n:] == [(False, 0, 1, 0)])
	b.disk.blocks[0] = b.volume.blocks[0]
	action(b, MOUNT)
	mounted(b)
	b.send(b"M23 PRINT.GCO\n")
	require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.string(SELECTED) == JOB)
	require(m.read(PAGE, 1) == 1)
	remove_running(b)
	require(b.disk.blocks == b.volume.blocks and not b.masked)
	require(not any(write for write, *_ in b.disk.transfers))
	require(b.commands == [(23, JOB), (23, JOB), (24, None)])
	return dict(actions=len(b.operations), selections=2, starts_by_m24=1, invalid_mounts=1, buffered_reports=1)


def verify(sections, entries):
	total = Counter()
	panel = ControlPanel(sections, entries)
	for clusters in (1000, 5000, 90000):
		with ExitStack() as stack:
			volume = card(b"M114\nM115\n", clusters=clusters)
			b = PanelCard(sections, entries, bytes(2048), False)
			b.connect(stack, panel, volume, volume.blocks, False)
			b.start(0x5c)
			b.check()
			total.update(exercise(b))
	return dict(total)
