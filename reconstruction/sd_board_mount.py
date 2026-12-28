"""Mount retained sectors from reset with one explicit volume registration input."""
from collections import deque
from itertools import product
from struct import unpack_from

from unicorn import arm_const as arm

import board_link as bl
from machine import FLASH, REGS, require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_card import INDEX, MODE, RESP, STATUS, TYPE
from sd_files import FILE, link
from sd_init import ADDRESS, Card, command_list
from sd_main_loop import SAVED_Z
from sd_media import Disk, Register
from sd_open import boot_volume
from sd_position import CURRENT, MOUNTED, RECORD, floating
from sd_power import OK
from sd_reads import DMA, arg
from sd_resume_file import DEST, HANDLE, PLANNED, SCALE

PFT = b"1:/mks_pft.sys"
NAMES = (b"1:/MksWifi.bin", b"1:/MksWifi_Web.bin", b"1:/MksWifi_WebView.bin", PFT)
ENABLE = 0x20009a24
COMMANDS = (b"G92 X40 Y40 Z5\n", b"M106 S84\n", b"G1 X41 Y42 Z6 F1500\n", b"M400\n", b"M114\n")
SAVED = b"P:0|T0:0.00|B:0.00|FanSp:84|h:0|m:0|Z:1.00|F:25.00|C:0|".ljust(100, b"\0")


class Volume:
	def __init__(self, clusters, size, base):
		self.clusters = clusters
		self.size = size
		self.base = base
		self.fat, self.blocks = boot_volume(clusters, size=size, partition=base)
		self.first = base+(32 if self.fat == 3 else 1)
		self.data = max(self.blocks)-(size if self.fat == 3 else 0)
		self.root = self.data if self.fat == 3 else self.data-2
		self.width = (self.root-self.first)//2
		self.total = self.data+clusters*size
		table = bytearray(512)
		for index in range(4 if self.fat == 3 else 3):
			link(table, self.fat, index, 0xfffffff)
		self.blocks[self.first] = self.blocks[self.first+self.width] = bytes(table)

	def mount_reads(self):
		return [0]+([self.base] if self.base else [])+([self.base+1] if self.fat == 3 else [])+[self.root]


class MountedBoard(bl.Board):
	devices = (*bl.Board.devices, "dialog_screen")

	def attach_card(self, volume, kind, blocks, register=True):
		self.volume = volume
		self.disk = Disk(self.m, kind, blocks, volume.total)
		self.request = register
		self.registered = False
		self.frame = None
		self.opens = []
		self.starts = []
		self.replies = {}
		self.at(self.entries["q5_sd_init"], self.identify)
		self.at(self.entries["q5_wifi_startup"], self.register)
		self.at(self.entries["q5_file_open"], self.open_file)

	def prepare(self, u, pc, size, data):
		super().prepare(u, pc, size, data)
		# Supply a fresh identification exchange on every power-up. Keep all
		# command arguments separate from the firmware's event stream.
		self.identification = Card(self.disk.kind)
		self.identification.identify()
		self.identification.select()
		self.identification.wide()
		self.card.commands.clear()
		for port in self.identification.ports:
			self.m.inputs[port] = Register(lambda p=port: self.answer(p))
		self.m.inputs[DMA] = Register(self.transfer)

	def identify(self, u, pc, size, data):
		require(not any(self.replies.values()))
		self.starts.append(len(self.disk.transfers))
		self.replies = {port: deque(values) for port, values in self.identification.ports.items()}
		self.card.commands.extend(self.identification.commands)

	def answer(self, port):
		if self.replies[port]:
			return self.replies[port].popleft()
		if port == INDEX:
			return self.disk.index()
		require(port in (STATUS, RESP), hex(port))
		return OK if port == STATUS else 0x900

	def transfer(self):
		require(not any(self.replies.values()))
		status = self.disk.transfer()
		write, sector, count, error = self.disk.transfers[-1]
		lba = arg(self.disk.kind, sector)
		address = ADDRESS << 16
		commands = self.card.commands
		commands.append((16, 512))
		if write:
			if count == 1:
				commands.extend([(13, address), (24, lba)])
			else:
				commands.extend([(55, address), (23, count), (25, lba)])
			if not error:
				commands.append((13, address))
		else:
			commands.append((17 if count == 1 else 18, lba))
		return status

	def register(self, u, pc, size, data):
		# Both boards see the same application call before the first Wi-Fi
		# probe. No result or behavior is assigned to any missing service.
		if not self.request or self.registered:
			return
		if self.frame is None:
			require(self.stages == [bl.CONSTRUCTOR, bl.CONFIG_FILE, bl.PRINT_SETUP])
			require(not self.m.read(VOLUMES+4) and not self.m.read(VOLUME, 1))
			self.frame = u.context_save()
			self.sp = u.reg_read(arm.UC_ARM_REG_SP)
			u.reg_write(REGS[0], 1)
			u.reg_write(REGS[1], VOLUME)
			u.reg_write(arm.UC_ARM_REG_LR, pc | 1)
			u.reg_write(arm.UC_ARM_REG_PC, self.entries["q5_volume_register"] | 1)
		else:
			require(u.reg_read(REGS[0]) == 0 and u.reg_read(arm.UC_ARM_REG_SP) == self.sp)
			require(self.m.read(VOLUMES+4) == VOLUME and not self.m.read(VOLUME, 1))
			self.registered = True
			u.context_restore(self.frame)
			self.frame = None
			self.m.events.append(("register", 1, VOLUME))

	def open_file(self, u, pc, size, data):
		self.opens.append((self.m.string(u.reg_read(REGS[1])), u.reg_read(REGS[2])))

	def device(self, u, pc, size, name):
		if name != "dialog_screen":
			return super().device(u, pc, size, name)
		require(u.reg_read(REGS[0]) == 2)
		self.calls[name] += 1
		self.m.events.append((name, 2))
		u.reg_write(arm.UC_ARM_REG_PC, u.reg_read(arm.UC_ARM_REG_LR))

	def start(self, fill):
		super().start(fill)
		require(self.registered == self.request and self.frame is None)
		require(self.m.read(TYPE, 1) == self.disk.kind and self.m.read(MODE, 1) == 1)
		require(not any(self.replies.values()))

	def send(self, line):
		first = len(self.card.commands)
		super().send(line)
		actual = command_list(e for e in self.m.events if e[0] == "write")
		require(actual == self.card.commands[first:], actual, self.card.commands[first:])


def compare(boards, label):
	bl.compare(boards, label)
	if len(boards) == 2:
		old, new = boards
		require(old.uart == new.uart and old.opens == new.opens and old.starts == new.starts, label)
		require(old.disk.transfers == new.disk.transfers and old.disk.blocks == new.disk.blocks, label)


def models(sections, entries, raw, offsets):
	if raw is not None:
		yield None, {name: FLASH+off for name, off in offsets.items()}, raw
	yield sections, entries, None


def session(systems, volume, kind, delta, register=True):
	boards = []
	for code, entries, raw in systems:
		board = MountedBoard(code, entries, bytes(2048), delta, raw)
		board.attach_card(volume, kind, volume.blocks, register)
		board.start(0x5a)
		require(board.opens == [(p, 1) for p in NAMES], board.opens)
		require(board.starts == ([0, 0] if register else [0]), board.starts)
		reads = volume.mount_reads() if register else []
		require(board.disk.transfers == [(False, n, 1, False) for n in reads], board.disk.transfers)
		require(board.m.read(VOLUME, 1) == (volume.fat if register else 0))
		require(board.disk.blocks == volume.blocks and not board.m.read(LOCKS))
		boards.append(board)
	compare(boards, "mount")
	return boards


def send(boards, line):
	for board in boards:
		board.send(line)
	compare(boards, line)


def save(boards):
	"""G92 changes the coordinate offset. Only the G1 changes the saved height."""
	for board in boards:
		require(not board.m.read(ENABLE, 1) and not board.m.read(CURRENT+8))
		board.m.write(ENABLE, 1, 1)
	for i, line in enumerate(COMMANDS):
		send(boards, line)
		for board in boards:
			m = board.m
			require(m.read(CURRENT+8) == floating(int(i >= 2)))
			require(m.read(SAVED_Z) == floating(int(i >= 3)))
			require(board.opens[4:] == ([(PFT, 0x12)] if i >= 3 else []))
			require(not m.read(HANDLE) and not m.read(LOCKS))
			if i < 3:
				require(board.disk.blocks == board.volume.blocks)
	for board in boards:
		vol = board.volume
		require(b"X:41.00 Y:42.00 Z:6.000" in board.uart[-1])
		require(board.interrupts["usart3_irq"] == sum(map(len, COMMANDS)))
		require(board.clock.count[bl.TIM2] and board.clock.count[bl.TIM4])
		entry = board.disk.blocks[vol.root][32:64]
		cluster, length = unpack_from("<HI", entry, 26)
		require(entry[:11] == b"MKS_PFT SYS" and length == 100)
		require(cluster == (18 if vol.fat == 3 else 3))
		sector = vol.data+(cluster-2)*vol.size
		require(board.disk.blocks[sector] == SAVED.ljust(512, b"\0"), board.disk.blocks[sector][:100])
		require(board.disk.blocks[vol.first] == board.disk.blocks[vol.first+vol.width])
		writes = [vol.root, sector, vol.first, vol.first+vol.width, vol.root]
		if vol.fat == 3:
			writes.append(vol.base+1)
		require([s for w, s, _, _ in board.disk.transfers if w] == writes)
	return sector


def restart(systems, boards, sector):
	after = []
	for (code, entries, raw), old in zip(systems, boards, strict=True):
		vol = old.volume
		board = MountedBoard(code, entries, old.eeprom, old.delta, raw)
		board.attach_card(vol, old.disk.kind, old.disk.blocks)
		board.start(0xe7)
		reads = vol.mount_reads()+[sector]
		require(board.opens == [(p, 1) for p in NAMES] and board.starts == [0, 0])
		require(board.disk.transfers == [(False, n, 1, False) for n in reads])
		require(board.disk.blocks == old.disk.blocks)
		m = board.m
		require(not m.read(FILE+MOUNTED, 1) and not m.read(LOCKS) and not m.read(HANDLE))
		require(board.calls["dialog_screen"] == 1 and not board.calls["menu_01"])
		require(m.read(RECORD, 1) == 0xa8 and board.eeprom[0x44c] == 0xa8)
		require(m.read(CURRENT+8) == m.read(RECORD+21) == floating(1))
		scale, = unpack_from("<f", m.cpu.mem_read(SCALE, 4))
		require(m.read(DEST) == m.read(PLANNED) == int(scale))
		require(m.read(RECORD+29, 2) == 25 and board.eeprom[0x494] == 84)
		after.append(board)
	compare(after, "restore")
	return after


def verify(sections, entries, raw=None, offsets=None):
	systems = list(models(sections, entries, raw, offsets))
	for delta in (False, True):
		session(systems, Volume(1000, 1, 0), 2, delta, False)
	resets, commands, transfers = 2, 0, 0
	for clusters, kind, delta in product((1000, 5000, 90000), (0, 2), (False, True)):
		volume = Volume(clusters, 2 if bool(kind) != delta else 1, 2048 if delta else 0)
		boards = session(systems, volume, kind, delta)
		sector = save(boards)
		after = restart(systems, boards, sector)
		send(after, b"M114\n")
		require(b"X:0.00 Y:0.00 Z:1.000 E:0.0000" in after[0].uart[-1])
		for name, n in (("sd_init", 2), ("volume_register", 1), ("file_open", 4), ("file_close", 1),
				("file_read", 1), ("load_resume_file", 1), ("resume_reopen", 1)):
			require(after[-1].visits["q5_"+name] == n, name)
		transfers += len(boards[0].disk.transfers)+len(after[0].disk.transfers)
		resets += 2
		commands += len(COMMANDS)+1
	return dict(resets=resets, commands=commands, transfers=transfers)
