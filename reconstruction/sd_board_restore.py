"""Follow the two recovery entry paths through seek, scan, pause and close."""
from contextlib import ExitStack
from struct import pack_into

from unicorn import arm_const as arm

from display_dispatch_test import FLAGS
from display_leveling import PAGE
from display_print_test import PRINT
from display_prompts import DIALOG
from machine import REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import BUFFER, DONE as COUNT, call, press, scratch
from sd_board_cancel import RecoveryBoard, prompt, saved
from sd_board_complete import foreground
from sd_board_irq import END
from sd_board_job import BACK, CURSOR, HISTORY, OPTIONS, TOGGLE, ControlPanel, handle, history, request, respond
from sd_board_mount import COMMANDS, NAMES, SAVED, compare, models
from sd_board_recover import ready
from sd_board_resume import CHAIN, DONE, JOB, MOVE, TAIL, prepare
from sd_board_select import OK
from sd_browser_event import SELECTED
from sd_files import FILE, POSITION
from sd_position import ACTIVE, MOUNTED, OFFSET, RECORD
from sd_reopen import STATUS

SAVED_AT, RESTART = 512, 1021
LINES = (*TAIL, b"G1 F600\n", b"M106 S52\n", b"G1 F900\n", b"M114\n", b"G1 F300\n", b"M106 S46\n")
PREFIX = (b"G1 X77 Y77 E77 F600\n".ljust(SAVED_AT-1, b"\n")+b"\n"+
	b";".ljust(RESTART-SAVED_AT-6, b"x")+b"\nM114\n")
DATA = PREFIX+b"".join(LINES)


class SeekBoard(RecoveryBoard):
	def connect(self, *args):
		super().connect(*args)
		self.seeks = []
		self.at(self.entries["q5_file_seek"], self.seeking)

	def seeking(self, u, pc, width, user):
		if u.reg_read(REGS[0]) != FILE:
			return
		m = self.m
		self.seeks.append((u.reg_read(REGS[1]), m.read(POSITION), m.read(FILE+OFFSET),
			m.read(FILE+ACTIVE, 1), u.reg_read(arm.UC_ARM_REG_PRIMASK)))

	def check(self):
		if not self.masked:
			return super().check()
		require(not self.pending and not self.suspended and not self.u.reg_read(arm.UC_ARM_REG_PRIMASK))
		require(self.served == [END]*(len(self.disk.transfers)-len(self.masked)))
		require(not any(failed for w, n, size, failed in self.disk.transfers))
		if not self.original:
			require(self.visits["q5_sdio_irq"] == len(self.served))


def media():
	volume, _, offset = prepare(90000, 2, 2048)
	require(offset == RESTART == len(PREFIX))
	root = bytearray(volume.blocks[volume.root])
	pack_into("<I", root, 64+28, len(DATA))
	volume.blocks[volume.root] = bytes(root)
	for i, cluster in enumerate(CHAIN):
		for n in range(volume.size):
			start = 512*(volume.size*i+n)
			volume.blocks[volume.data+volume.size*(cluster-2)+n] = DATA[start:start+512].ljust(512, b"\0")
	return volume


def retained(systems, panel):
	before, sector = saved(systems, panel, media())
	# Set the retained P field to the second sector. A move at byte zero
	# has all three axes and would stop a scanner that forgot this seek.
	for b in before:
		line = SAVED.rstrip(b"\0").replace(b"P:0|", b"P:%d|" % SAVED_AT)
		b.disk.blocks[sector] = line.ljust(512, b"\0")
	return before, sector


def reboot(stack, systems, panel, old, mounted, supply_path=False):
	boards = []
	for (code, entries, raw), previous in zip(systems, old, strict=True):
		image = bytearray(previous.eeprom)
		if supply_path:
			image[0x474:0x494] = JOB.ljust(32, b"\0")
		else:
			require(image[0x474:0x494] == JOB.ljust(32, b"\0"))
		b = SeekBoard(code, entries, image, True, raw)
		b.connect(stack, panel, previous.volume, previous.disk.blocks, mounted)
		b.start(0xad)
		b.check()
		boards.append(b)
	compare(boards, "restart with mounted input" if mounted else "restart after abort")
	return boards


def load_job(stack, systems, panel, before, sector, mounted):
	if mounted:
		boards = reboot(stack, systems, panel, before, True, supply_path=True)
	else:
		boards = prompt(stack, systems, panel, before, sector, SeekBoard)
		for b in boards:
			require(not b.seeks and not b.m.read(FILE) and b.m.read(CURSOR) == HISTORY)
		ready(boards, DATA)
		press(boards, OK, 6)
	return boards


def restored(boards, mounted):
	expected = [(SAVED_AT, 0, SAVED_AT, 0, 0), (RESTART, RESTART+len(MOVE), RESTART, 0, 1)]
	for b in boards:
		m, vol = b.m, b.volume
		require(b.opens == [(p, 1) for p in (*NAMES, JOB)])
		require(b.answers == ([] if mounted else [1]))
		require(b.seeks == expected and m.read(FILE+MOUNTED, 1) == mounted, b.seeks)
		require(m.read(RECORD+0x24) == SAVED_AT and m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8)
		first, second = [vol.data+(cluster-2)*vol.size for cluster in CHAIN]
		require(b.masked == [first+1, vol.first, second, first+1], b.masked)
		require(m.read(PAGE, 1) == 6 and not m.read(PRINT+5, 1) and not m.read(FLAGS, 1))
		require(m.read(STATUS, 1) == 4 and m.read(CURSOR) == HISTORY)
		handle(m, len(DATA), RESTART, 0)
		b.check()
	visits = boards[-1].visits
	require(visits["q5_resume_reopen"] == visits["q5_resume_position"] == visits["q5_resume_print"] == 1)
	require(visits["q5_file_seek"] == 2)


def progress(boards, count, active, opened=True):
	offset = RESTART
	slots = []
	for line in LINES[:count]:
		offset += len(line)
		if line.startswith(b"G1"):
			slots.append(offset)
	for b in boards:
		handle(b.m, len(DATA), offset, active, opened)
		history(b.m, slots)
		require(len(b.seeks) == 2 and b.chip.access == boards[0].chip.access)
		b.check()


def resume_then_pause(boards):
	press(boards, TOGGLE, 5)
	request(boards, 0, 1015, 2, 1)
	progress(boards, 0, 0)
	respond(boards, 1)
	# Finish the planned movement with the board timer schedule before
	# M400. Use a separate pass for the next periodic service and touch.
	foreground(boards, MOVE)
	progress(boards, 1, 1)
	foreground(boards, LINES[1])
	progress(boards, 2, 1)
	press(boards, TOGGLE, 6)
	request(boards, 1, 1014, 1, 0)
	progress(boards, 6, 1)
	respond(boards, 0)
	progress(boards, 6, 0)


def removed(boards):
	for b in boards:
		vol, blocks = b.volume, b.disk.blocks
		require(blocks[vol.root][32] == 0xe5 and blocks[vol.root][64:] == vol.blocks[vol.root][64:])
		require(blocks[vol.first] == blocks[vol.first+vol.width] == vol.blocks[vol.first])
		for cluster in CHAIN:
			for i in range(vol.size):
				sector = vol.data+(cluster-2)*vol.size+i
				require(blocks[sector] == vol.blocks[sector])
		writes = [n for write, n, size, fail in b.disk.transfers if write]
		require(writes == [vol.root, vol.first, vol.first+vol.width, vol.base+1], writes)


def finish(boards):
	press(boards, TOGGLE, 5)
	request(boards, 2, 1015, 2, 1)
	progress(boards, 6, 0)
	respond(boards, 1)
	press(boards, BACK, 3)
	progress(boards, 10, 1)
	foreground(boards, "end of file after resume")
	progress(boards, 10, 0)
	for b in boards:
		require(b.uart[-1] == DONE and not b.m.read(STATUS, 1))
		require(b.m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa9)
	removed(boards)
	press(boards, OPTIONS, 1)
	progress(boards, 10, 0, False)


def abort(boards):
	press(boards, OPTIONS, 21)
	progress(boards, 6, 0)
	press(boards, OK, 1)
	progress(boards, 6, 0)
	request(boards, 2, 1108, 4, 0)
	removed(boards)
	for b in boards:
		require(b.m.read(RECORD, 1) == b.eeprom[0x44c] == 0xa8 and b.m.read(STATUS, 1) == 4)
	respond(boards, 0)
	with scratch(boards):
		call(boards, 0, "file_close", FILE)
	progress(boards, 6, 0, False)


def reopened(boards):
	# A fresh handle starts at zero while the logical position stays at EOF.
	# Seek independently and verify the split command from both clusters.
	with scratch(boards):
		m = call(boards, 0, "file_open", FILE, SELECTED, 1)
		require(not m.read(POSITION) and m.read(FILE+OFFSET) == len(DATA))
		call(boards, 0, "file_seek", FILE, RESTART)
		m = call(boards, 0, "file_read", FILE, BUFFER, len(MOVE), COUNT)
		require(m.read(COUNT) == len(MOVE) and m.cpu.mem_read(BUFFER, len(MOVE)) == MOVE)
		require(m.read(POSITION) == RESTART+len(MOVE) and m.read(FILE+OFFSET) == len(DATA))
		call(boards, 0, "file_close", FILE)
	for b in boards:
		require(not b.m.read(FILE) and not b.m.read(LOCKS) and not b.m.read(FILE+ACTIVE, 1))
		require(len(b.seeks) == 3 and b.seeks[-1] == (RESTART, 0, len(DATA), 0, 0))


def after_stop(stack, systems, panel, old, mounted):
	# No edit to the retained EEPROM or card after the stop. Only the
	# mounted input differs between the two fresh boots.
	boards = reboot(stack, systems, panel, old, mounted)
	for b, last in zip(boards, old, strict=True):
		m = b.m
		require(b.eeprom == last.eeprom and b.disk.blocks == last.disk.blocks)
		require(m.read(RECORD, 1) == 0xa8 and m.read(RECORD+0x24) == SAVED_AT)
		require(m.string(SELECTED) == JOB and not m.read(FILE+ACTIVE, 1))
		require(m.read(CURSOR) == HISTORY)
		if not mounted:
			require(m.read(PAGE, 1) == 21 and m.read(DIALOG, 1) == 2 and not m.read(FILE))
			require(b.opens == [(p, 1) for p in NAMES] and not m.read(LOCKS) and not b.seeks)
	if mounted:
		restored(boards, True)
	return boards


def verify(sections, entries, raw=None, offsets=None):
	panel = ControlPanel(sections, entries)
	systems = list(models(sections, entries, raw, offsets))
	before, sector = retained(systems, panel)
	groups = [before]
	for mounted in (True, False):
		with ExitStack() as stack:
			boards = load_job(stack, systems, panel, before, sector, mounted)
			groups.append(boards)
			restored(boards, mounted)
			old = boards[-1].visits["q5_dispatch_command"]
			resume_then_pause(boards)
			if mounted:
				finish(boards)
				reopened(boards)
			else:
				abort(boards)
			require(boards[-1].visits["q5_dispatch_command"] == old+(10 if mounted else 6))
	for mounted in (False, True):
		with ExitStack() as stack:
			groups.append(after_stop(stack, systems, panel, boards, mounted))
	return dict(resets=len(groups), serial=len(COMMANDS)+1, touches=10, dispatched=16,
		seeks=sum(len(getattr(g[0], "seeks", ())) for g in groups),
		masked_reads=sum(len(g[0].masked) for g in groups), sdio=sum(len(g[0].served) for g in groups),
		eeprom=sum(g[0].chip.access.total() for g in groups))
