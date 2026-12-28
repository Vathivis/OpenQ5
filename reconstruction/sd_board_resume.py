"""Follow a retained file through startup scanning, command dispatch, EOF and another reset."""
from itertools import product
from struct import pack

from unicorn import arm_const as arm

from board_link import TIM2, TIM4
from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_mount import COMMANDS, NAMES, MountedBoard, Volume, compare, models, save, session
from sd_files import FILE, POSITION, link
from sd_init import command_list
from sd_names import short_entry
from sd_position import ACTIVE, AXES, CURRENT, MOUNTED, OFFSET, RECORD, floating
from sd_reopen import MENU, SELECTED, STATUS
from sd_scan import PENDING

JOB = b"1:/PRINT.GCO"
MOVE = b"G1 X1 Y2 Z2 E1 F1500\n"
TAIL = (MOVE, b"M400\n", b"M106 S73\n", b"M114\n")
CHAIN = (5, 8)
FAN = 0x2000202a
OUTPUTS = (b"", b"", b"Fanspeed:73\r\n", b"X:1.00 Y:2.00 Z:2.000 E:1.0000\r\n")
DONE = b"Done printing file\r\nmks Done\r\n"


def prepare(clusters, size, base):
	vol = Volume(clusters, size, base)
	offset = 512*size-3
	prefix = b";".ljust(offset-6, b"x")+b"\nM114\n"
	require(len(prefix) == offset)
	data = prefix+b"".join(TAIL)
	root = bytearray(vol.blocks[vol.root])
	root[32] = 0xe5  # This slot is available for the recovery file.
	root[64:96] = short_entry(b"PRINT   GCO", CHAIN[0], len(data))
	vol.blocks[vol.root] = bytes(root)
	table = bytearray(vol.blocks[vol.first])
	for i, cluster in enumerate(CHAIN):
		link(table, vol.fat, cluster, CHAIN[i+1] if i+1 < len(CHAIN) else 0xfffffff)
		for j in range(size):
			begin = 512*(size*i+j)
			vol.blocks[vol.data+size*(cluster-2)+j] = data[begin:begin+512].ljust(512, b"\0")
	vol.blocks[vol.first] = vol.blocks[vol.first+vol.width] = bytes(table)
	return vol, data, offset


class ResumeBoard(MountedBoard):
	devices = (*MountedBoard.devices, "menu_06")

	def attach_job(self, volume, kind, blocks):
		self.attach_card(volume, kind, blocks)
		self.at(self.entries["q5_load_resume_file"], self.mount_input)

	def mount_input(self, u, pc, width, data):
		require(self.m.read(VOLUME, 1) == self.volume.fat and not self.m.read(FILE+MOUNTED, 1))
		self.m.write(FILE+MOUNTED, 1, 1)
		self.m.events.append(("mounted",))

	def device(self, u, pc, size, name):
		if name != "menu_06":
			return super().device(u, pc, size, name)
		m = self.m
		require(m.read(MENU, 1) == 3 and not m.read(MENU+50, 1))
		self.calls[name] += 1
		m.events.append((name, m.read(POSITION), m.read(FILE+OFFSET)))
		u.reg_write(arm.UC_ARM_REG_PC, u.reg_read(arm.UC_ARM_REG_LR))

	def step(self):
		first = len(self.card.commands)
		self.m.events.clear()
		self.respond()
		self.run_to_poll(self.resume)
		self.advance()
		actual = command_list(e for e in self.m.events if e[0] == "write")
		require(actual == self.card.commands[first:], actual, self.card.commands[first:])


def recovered(systems, before):
	boards = []
	for (code, entries, raw), old in zip(systems, before, strict=True):
		# The job selection service is unavailable. Supply the saved path as
		# EEPROM input. Keep all other EEPROM bytes and all saved sectors.
		image = bytearray(old.eeprom)
		image[0x474:0x494] = JOB.ljust(32, b"\0")
		board = ResumeBoard(code, entries, image, old.delta, raw)
		board.attach_job(old.volume, old.disk.kind, old.disk.blocks)
		board.start(0xcd)
		boards.append(board)
	compare(boards, "resume from card")
	return boards


def next_step(boards, label):
	for board in boards:
		board.step()
	compare(boards, label)


def check_scan(board, data, offset, sector):
	m, volume = board.m, board.volume
	first, second = [volume.data+(c-2)*volume.size for c in CHAIN]
	scan = [*range(first, first+volume.size), volume.first, second, first+volume.size-1]
	reads = volume.mount_reads()+[sector]+scan
	require(board.disk.transfers == [(False, n, 1, False) for n in reads])
	require(board.opens == [(p, 1) for p in (*NAMES, JOB)])
	require(board.calls["menu_06"] == 1 and not board.calls["menu_01"] and not board.calls["dialog_screen"])
	require(m.string(SELECTED) == JOB and m.read(FILE) == m.read(LOCKS) == VOLUME)
	require(m.read(FILE+12) == m.read(FILE+0x45c) == len(data))
	require(m.read(RECORD, 1) == 0xa8 and board.eeprom[0x44c] == 0xa8)
	require(m.read(CURRENT+8) == floating(1) and m.read(FAN, 1) == 84)
	require(m.cpu.mem_read(AXES, 16) == pack("<4f", 1, 2, 1, 1))
	require(not m.read(FILE+ACTIVE, 1) and not m.read(PENDING, 1) and m.read(STATUS, 1) == 4)
	require(m.read(POSITION) == m.read(FILE+OFFSET) == offset)
	require(board.uart[-1].endswith(b" Size:%d\r\nFile selected\r\n" % len(data)))


def run_job(boards, data, offset):
	for board in boards:
		# Explicit permission to consume the file, with no inferred UI action.
		board.m.write(FILE+ACTIVE, 1, 1)
	for i, (line, reply) in enumerate(zip(TAIL, OUTPUTS, strict=True)):
		next_step(boards, line)
		offset += len(line)
		for board in boards:
			m = board.m
			require(m.read(FILE+ACTIVE, 1) == 1 and not m.read(PENDING, 1))
			require(m.read(POSITION) == m.read(FILE+OFFSET) == offset)
			require(m.read(CURRENT+8) == floating(2) and m.read(FAN, 1) == (73 if i >= 2 else 84))
			require(board.uart[-1] == reply, reply, board.uart[-1])
			require(not any(write for write, *_ in board.disk.transfers))
	require(offset == len(data))
	next_step(boards, b"EOF")
	for board in boards:
		m, vol = board.m, board.volume
		require(board.uart[-1] == DONE and not m.read(FILE+ACTIVE, 1) and not m.read(STATUS, 1))
		require(m.read(RECORD, 1) == 0xa9 and board.eeprom[0x44c] == 0xa9)
		require(m.read(POSITION) == m.read(FILE+OFFSET) == len(data))
		# The active flag clears at EOF. The job still has an open handle.
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and not m.read(LOCKS+12))
		require(board.clock.count[TIM2] and board.clock.count[TIM4])
		writes = [vol.root, vol.first, vol.first+vol.width]
		if vol.fat == 3:
			writes.append(vol.base+1)
		require([s for w, s, _, _ in board.disk.transfers if w] == writes)
		require(board.disk.blocks[vol.root][32] == 0xe5)
		require(board.disk.blocks[vol.root][64:] == vol.blocks[vol.root][64:])
		require(board.disk.blocks[vol.first] == board.disk.blocks[vol.first+vol.width] == vol.blocks[vol.first])
		for c in CHAIN:
			for j in range(vol.size):
				sector = vol.data+(c-2)*vol.size+j
				require(board.disk.blocks[sector] == vol.blocks[sector])
	for name, n in (("resume_reopen", 1), ("resume_print", 1), ("dispatch_command", len(TAIL)), ("fat_unlink", 1)):
		require(boards[-1].visits["q5_"+name] == n, name, boards[-1].visits["q5_"+name])


def confirm(systems, boards):
	after = []
	for (code, entries, raw), old in zip(systems, boards, strict=True):
		board = MountedBoard(code, entries, old.eeprom, old.delta, raw)
		board.attach_card(old.volume, old.disk.kind, old.disk.blocks)
		board.start(0xb6)
		require(board.opens == [(p, 1) for p in NAMES] and board.calls["menu_01"] == 1)
		require(board.m.read(RECORD, 1) == 0xa9 and board.eeprom == old.eeprom)
		require(not board.m.read(FILE) and not board.m.read(LOCKS))
		require(board.disk.blocks == old.disk.blocks)
		require(board.disk.transfers == [(False, n, 1, False) for n in old.volume.mount_reads()])
		after.append(board)
	compare(after, "reset after EOF")
	return after


def exercise(systems, clusters, kind, delta):
	volume, data, offset = prepare(clusters, 2 if delta else 1, 2048 if kind else 0)
	before = session(systems, volume, kind, delta)
	sector = save(before)
	boards = recovered(systems, before)
	for board in boards:
		check_scan(board, data, offset, sector)
	run_job(boards, data, offset)
	after = confirm(systems, boards)
	return sum(len(group[0].disk.transfers) for group in (before, boards, after))


def verify(sections, entries, raw=None, offsets=None):
	systems = list(models(sections, entries, raw, offsets))
	sessions = list(product((1000, 5000, 90000), (0, 2), (False, True)))
	transfers = sum(exercise(systems, *args) for args in sessions)
	return dict(resets=len(sessions)*3, serial=len(sessions)*len(COMMANDS),
		dispatched=len(sessions)*len(TAIL), transfers=transfers)
