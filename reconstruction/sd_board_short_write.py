"""Compare actual short writes on a full FAT volume and dispatch the stored prefix."""
from collections import Counter
from struct import pack_into

from unicorn import arm_const as arm

from machine import EXIT, REGS, require
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import BUFFER, DONE, STACK, call, scratch
from sd_board_capture import line
from sd_board_capture_replay import ReplayBoard, open_job, readback
from sd_board_close_fault import FLAGS, PATH, persisted
from sd_board_complete import foreground
from sd_board_mount import Volume, models
from sd_board_multi import mount
from sd_board_resume import DONE as COMPLETE, FAN
from sd_files import FILE, POSITION, link as set_link
from sd_names import short_entry
from sd_position import ACTIVE, OFFSET
from sd_scan import DEBUG

COMMAND = b"M106 S73\n"


class FullBoard(ReplayBoard):
	def call(self, operation, args):
		if self.volume.fat != 3 or operation != "file_write":
			return super().call(operation, args)
		# The normal frame permits two million instructions. A complete
		# search for a free cluster on FAT32 needs a longer instruction budget.
		u = self.u
		require(self.paused and u.reg_read(arm.UC_ARM_REG_SP) > STACK)
		require(not u.reg_read(arm.UC_ARM_REG_PRIMASK) and len(args) == 4)
		save = u.context_save()
		preserved = [u.reg_read(r) for r in REGS[4:12]]
		for reg, value in zip(REGS, args):
			u.reg_write(reg, value)
		u.reg_write(arm.UC_ARM_REG_SP, STACK)
		u.reg_write(arm.UC_ARM_REG_LR, EXIT | 1)
		u.emu_start(self.entries["q5_file_write"] | 1, EXIT, count=20000000)
		require(u.reg_read(arm.UC_ARM_REG_PC) == EXIT and u.reg_read(arm.UC_ARM_REG_SP) == STACK)
		require(not u.reg_read(arm.UC_ARM_REG_PRIMASK) and preserved == [u.reg_read(r) for r in REGS[4:12]])
		result = u.reg_read(REGS[0])
		u.context_restore(save)
		self.probes += 1
		return result


def packed(clusters, free):
	v = Volume(clusters, 1, 2048)
	first = 4 if v.fat == 3 else 3
	at = first+free
	end = clusters+2
	fat = bytearray(v.width*512)
	fat[:512] = v.blocks[v.first]
	for cluster in range(at, end):
		set_link(fat, v.fat, cluster, cluster+1 if cluster+1 < end else 0xfffffff)
	for n in range(v.width):
		v.blocks[v.first+n] = v.blocks[v.first+v.width+n] = bytes(fat[n*512:n*512+512])
	root = bytearray(v.blocks[v.root])
	root[32] = 0xe5
	root[64:96] = short_entry(b"FULL    BIN", at, (end-at)*512)
	v.blocks[v.root] = bytes(root)
	if v.fat == 3:
		info = bytearray(v.blocks[v.base+1])
		pack_into("<II", info, 488, free, first-1)
		v.blocks[v.base+1] = bytes(info)
	return v


def prefix(left):
	# A writer sees the exact line as delivered before the first NUL.
	lines = [b"M117 "+bytes([65+i])*78+b"\n" for i in range(6)]
	lines[-1] = lines[-1][:-1]+b"Z"*(8-left)+b"\n"
	require(sum(map(len, lines)) == 512-left)
	return lines


def save(boards, lines, count):
	m = open_job(boards, PATH, 10)
	offset = 0
	with scratch(boards):
		for i, data in enumerate((*lines, COMMAND)):
			for b in boards:
				b.m.write(BUFFER, data)
				b.m.write(DONE, 0xeeeeeeee)
			call(boards, 0, "file_write", FILE, BUFFER, len(data), DONE)
			done = len(data) if i < len(lines) else count
			offset += done
			require(m.read(DONE) == done and m.read(POSITION) == m.read(FILE+12) == offset)
			require(not m.read(FLAGS, 1) & 0x80)
		call(boards, 0, "file_close", FILE)
		require(not m.read(FILE) and not m.read(LOCKS))
	for b in boards:
		require(persisted(b) == offset and not any(t[-1] for t in b.disk.transfers))
		v = b.volume
		for i in range(v.width):
			require(b.disk.blocks[v.first+i] == b.disk.blocks[v.first+v.width+i])


def play(boards, lines, count):
	for b in boards:
		b.m.write(DEBUG, 1, 1)
	cmd = b"M32 "+PATH[3:]
	line(boards, cmd+b"\n", cmd, 0x8002, PATH[3:], command=True)
	require(boards[0].requests == [(32, PATH[3:])])
	data = b"".join(lines)+COMMAND[:count]
	readback(boards, PATH, data)
	for row in data.splitlines():
		foreground(boards, row)
		for b in boards:
			require(b.played[-1][0] == row and b.played[-1][1][89] == 1)
	foreground(boards, "physical EOF")
	for b in boards:
		require(len(b.played) == len(lines)+bool(count))
		require(b.m.read(FILE+OFFSET) == b.m.read(POSITION) == len(data))
		require(not b.m.read(FILE+ACTIVE, 1) and b.uart[-1] == COMPLETE)
		require(b.m.read(FAN, 1) == {0: 0, 7: 7, 8: 73}[count])
		b.check()
	with scratch(boards):
		call(boards, 0, "file_close", FILE)


def exercise(systems, clusters, remaining):
	volume = packed(clusters, int(remaining is not None))
	lines = [] if remaining is None else prefix(remaining)
	count = remaining or 0
	boards = mount(systems, volume, 2, False, cls=FullBoard)
	save(boards, lines, count)
	after = mount(systems, volume, 2, False, boards, FullBoard)
	play(after, lines, count)
	return dict(resets=2, commands=1, attempts=1, partial=int(bool(count)), accepted=count,
		played=len(after[0].played), sdio=len(boards[0].served)+len(after[0].served))


def verify(sections, entries, raw=None, offsets=None):
	total = Counter()
	systems = list(models(sections, entries, raw, offsets))
	for k in (1000, 5000, 66000):
		for remaining in (None, 0, 7, 8):
			total.update(exercise(systems, k, remaining))
	return dict(total)
