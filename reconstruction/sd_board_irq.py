"""Schedule the actual SDIO handler after a DMA poll on the mounted board."""
from itertools import product
from struct import unpack_from

import unicorn as uc
from unicorn import arm_const as arm

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_board_mount import COMMANDS, ENABLE, NAMES, SAVED, MountedBoard, Volume, compare, models, save, send
from sd_card import ARG, CLEAR, COMPLETE, CONTROL, ERROR, FIFO, LENGTH, MASK, STATUS, STOP
from sd_media import Disk
from sd_position import CURRENT, RECORD, floating
from sd_reads import DMA, TC, arg, dma_value
from sd_resume_file import HANDLE

END = 0x100
TRANSFER = 0xc33a
ERRORS = {END: 0, 2: 2, 8: 4, 32: 6, 16: 5, 512: 7}


class Channel(Disk):
	"""Move bytes only. The peripheral model never sets either driver status byte."""
	def transfer(self):
		m = self.m
		control = dma_value(m, 0x44)
		write = bool(control & 16)
		lba = self.reg(ARG)
		sector = lba if self.kind == 2 else lba//512
		buffer = dma_value(m, 0x50)
		require(sector < self.capacity and lba == arg(self.kind, sector))
		require(self.index() == (24 if write else 17) and self.reg(LENGTH) == 512)
		require(self.reg(CONTROL) & 8 and control & 1 and not buffer & 3)
		require(dma_value(m, 0x48) == 128 and dma_value(m, 0x4c) == FIFO)
		self.transfers.append((write, sector, 1, self.fail))
		if not self.fail:
			if write:
				self.blocks[sector] = bytes(m.cpu.mem_read(buffer, 512))
			else:
				m.write(buffer, self.blocks.get(sector, bytes(512)))
		return TC


class InterruptBoard(MountedBoard):
	def attach_irq(self, volume, kind, blocks, failure=None, flag=END):
		self.attach_card(volume, kind, blocks)
		self.disk = Channel(self.m, kind, blocks, volume.total)
		self.failure = failure
		self.fault = flag
		self.pending = False
		self.suspended = None
		self.served = []
		# Include the local transfer functions following each public entry.
		# Do not install a block hook in the delay or stepper loops.
		for key in ("q5_sd_read_blocks", "q5_sd_write_blocks"):
			pc = self.entries[key]
			next_pc = min(p for p in self.entries.values() if p > pc)
			self.u.hook_add(uc.UC_HOOK_BLOCK, self.schedule, None, pc, next_pc-1)

	def answer(self, port):
		if self.suspended and port == STATUS:
			return self.flag
		return super().answer(port)

	def transfer(self):
		# The first poll reports no completion. A write polls a second time
		# after the interrupt. A single read can use the completion byte.
		for event in reversed(self.m.events):
			if event[:2] == ("read", DMA):
				return TC
			if event[:2] == ("write", DMA+4):
				break
		else:
			raise AssertionError("DMA poll before channel setup")
		require(not self.pending and not self.suspended)
		self.pending = True
		return 0

	def schedule(self, u, pc, width, user):
		# Interrupt at the first branch after polling. Save the foreground
		# context and leave room for the eight-word hardware frame as in Board.
		if self.suspended:
			if pc == self.return_pc:
				require(u.reg_read(arm.UC_ARM_REG_SP) == self.sp-32)
				require(self.disk.reg(CLEAR) == self.clear | self.flag)
				require(self.disk.reg(MASK) == self.mask & ~TRANSFER)
				require(self.m.read(ERROR, 1) == ERRORS[self.flag])
				require(self.m.read(COMPLETE, 1) == (self.flag == END))
				self.served.append(self.flag)
				u.context_restore(self.suspended)
				self.suspended = None
			return
		if not self.pending:
			return
		self.pending = False
		require(not u.reg_read(arm.UC_ARM_REG_PRIMASK), "SDIO is masked", hex(pc))
		require(not self.m.read(ERROR, 2) and not self.m.read(STOP, 1))
		self.flag = self.fault if len(self.served) == self.failure else END
		self.clear, self.mask = self.disk.reg(CLEAR), self.disk.reg(MASK)
		require(self.mask & self.flag, "Interrupt not enabled", hex(self.mask), self.flag)
		self.disk.fail = self.flag != END
		require(super().transfer() == TC)
		require(not self.m.read(ERROR, 2))
		self.sp = u.reg_read(arm.UC_ARM_REG_SP)
		self.return_pc = pc
		self.suspended = u.context_save()
		u.reg_write(arm.UC_ARM_REG_SP, self.sp-32)
		u.reg_write(arm.UC_ARM_REG_LR, pc | 1)
		u.reg_write(arm.UC_ARM_REG_PC, self.interrupt_address("sdio_irq"))

	def check(self):
		require(not self.pending and not self.suspended and self.served)
		require(len(self.served) == len(self.disk.transfers))
		for i, (flag, (_, _, _, failed)) in enumerate(zip(self.served, self.disk.transfers, strict=True)):
			require(flag == (self.fault if i == self.failure else END))
			require(failed == (flag != END))
		if not self.original:
			require(self.visits["q5_sdio_irq"] == len(self.served), self.visits["q5_sdio_irq"], self.served)


def start(systems, volume, kind, failure=None, flag=END):
	boards = []
	for code, entries, raw in systems:
		board = InterruptBoard(code, entries, bytes(2048), kind == 2, raw)
		board.attach_irq(volume, kind, volume.blocks, failure, flag)
		board.start(0x43)
		board.check()
		require(board.opens == [(p, 1) for p in NAMES] and board.m.read(VOLUME, 1) == volume.fat)
		boards.append(board)
	compare(boards, "mount with SDIO IRQ")
	return boards


def plan(volume, failure):
	vol = volume
	reads = vol.mount_reads()
	info_error = vol.fat == 3 and failure == 2
	cluster = (4 if info_error else 18) if vol.fat == 3 else 3
	sector = vol.data+(cluster-2)*vol.size
	steps = [(True, vol.root), (False, vol.first), (True, sector), (True, vol.first),
		(True, vol.first+vol.width), (False, vol.root), (True, vol.root)]
	if vol.fat == 3 and not info_error:
		steps.append((True, vol.base+1))
	if failure is not None:
		index = failure-len(reads)
		if failure in (0, 1):
			# The next image probe initializes the card again.
			reads = reads[:failure+1]+reads
		elif index == -1:
			reads = reads+[vol.root]
		elif index in (0, 1):
			steps = steps[:index+1]+[(True, vol.root)]
		elif index in (2, 3, 5, 6):
			steps = steps[:index+1]
	return [(False, n) for n in reads]+steps, sector


def check_write(board, failure):
	vol, disk, m = board.volume, board.disk, board.m
	operations, sector = plan(vol, failure)
	require(disk.transfers == [(w, s, 1, i == failure) for i, (w, s) in enumerate(operations)],
		disk.transfers, operations)
	require(board.starts == ([0, 0, failure+1] if failure in (0, 1) else [0, 0]))
	index = -1 if failure is None else failure-len(vol.mount_reads())
	stuck = index in (2, 3, 5, 6)
	empty = stuck or index in (0, 1)
	require(m.read(LOCKS) == m.read(HANDLE) == (VOLUME if stuck else 0))
	entry = disk.blocks[vol.root][32:64]
	require(entry[:11] == b"MKS_PFT SYS" and unpack_from("<I", entry, 28)[0] == (0 if empty else 100))
	require((disk.blocks[vol.first] != disk.blocks[vol.first+vol.width]) == (index == 4))
	if index in (0, 1, 2):
		require(sector not in disk.blocks)
	else:
		require(disk.blocks[sector][:100] == SAVED)
	return None if empty else sector


def reboot(systems, boards, sector):
	after = []
	for (code, entries, raw), old in zip(systems, boards, strict=True):
		board = InterruptBoard(code, entries, old.eeprom, old.delta, raw)
		board.attach_irq(old.volume, old.disk.kind, old.disk.blocks)
		board.start(0xdf)
		board.check()
		expected = old.volume.mount_reads()+([] if sector is None else [sector])
		require(board.disk.transfers == [(False, n, 1, False) for n in expected])
		require(board.disk.blocks == old.disk.blocks)
		m = board.m
		require(not m.read(HANDLE) and not m.read(LOCKS))
		# Even an empty recovery file sets the scan marker.
		require(m.read(RECORD, 1) == 0xa8 and board.eeprom[0x44c] == 0xa8)
		require(m.read(CURRENT+8) == floating(int(sector is not None)))
		require(board.calls["nv_write"] == (1 if sector is None else 9))
		require(board.calls["dialog_screen"] == 1)
		after.append(board)
	compare(after, "SDIO restart")
	return after


def exercise(systems, volume, kind, failure, flag):
	boards = start(systems, volume, kind, failure, flag)
	if failure is None:
		save(boards)
	else:
		for board in boards:
			board.m.write(ENABLE, 1, 1)
		for line in COMMANDS:
			send(boards, line)
	for board in boards:
		board.check()
		sector = check_write(board, failure)
	after = reboot(systems, boards, sector)
	return len(boards[0].served)+len(after[0].served)


def verify(sections, entries, raw=None, offsets=None):
	systems = list(models(sections, entries, raw, offsets))
	interrupts, sessions, faults = 0, 0, set()
	for clusters, kind in product((1000, 5000, 90000), (0, 2)):
		volume = Volume(clusters, 2, 2048)
		interrupts += exercise(systems, volume, kind, None, END)
		sessions += 1
		for i, (write, _) in enumerate(plan(volume, None)[0]):
			flag = (2, 8, 16 if write else 32, 512)[(i+kind+volume.fat) % 4]
			faults.add((write, flag))
			interrupts += exercise(systems, volume, kind, i, flag)
			sessions += 1
	require(faults == {(w, f) for w in (False, True) for f in (2, 8, 16 if w else 32, 512)})
	return dict(resets=2*sessions, commands=sessions*len(COMMANDS), interrupts=interrupts, failures=sessions-6)
