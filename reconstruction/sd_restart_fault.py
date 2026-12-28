"""Interrupt a save at sector boundaries, then restart from the retained sectors."""
from itertools import product
from struct import pack, unpack_from

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_card import ARG
from sd_cold_resume import PFT, boot, enable, loop_pass
from sd_config_defaults import CURRENT as VERSION_ID, MAGIC, MIRROR, PROBE, VERSION
from sd_files import FILE, POSITION
from sd_main_loop import PAUSED, SAVED_Z, TIME, boundaries, run, section
from sd_media import FOLDER, PATH as JOB, Register, Session
from sd_mkdir import mkdir
from sd_open import SECOND as OTHER, close, opened, read
from sd_position import AXES, BED, CURRENT, FIRST, OFFSET, RECORD, floating, record
from sd_print_link import LINKED
from sd_reads import DMA, dma_value
from sd_resume_file import HANDLE
from sd_resume_link import mapped_input, write_file
from sd_startup_link import SIZE

MOVES = (b"G1 X11 Y-12 E1\n", b"G1 X21 Y-22 E2\n", b"G1 X31 Y-32 E3\n")
STEP = (0, len(MOVES[0]), len(MOVES[0]+MOVES[1]))
ROOT_NAME = b"MKS_PFT SYS"


class Trace:
	"""Inject one error at a chosen DMA transfer and keep completed writes."""
	def __init__(self, disk, fail):
		self.disk = disk
		self.fail = fail
		self.calls = []
		self.snapshots = [dict(disk.blocks)]

	def transfer(self):
		disk = self.disk
		write = bool(dma_value(disk.m, 0x44) & 16)
		sector = disk.reg(ARG) // (1 if disk.kind == 2 else 512)
		error = self.fail == len(self.calls)
		disk.fail = (write, sector) if error else None
		result = disk.transfer()
		entry = disk.transfers[-1]
		require(entry == (write, sector, 1, error))
		self.calls.append(entry)
		if write and not error:
			self.snapshots.append(dict(disk.blocks))
		return result


def line(position, stage):
	return (b"P:%d|T0:211.50|B:56.75|FanSp:140|h:14|m:59|Z:%d.25|F:2700.00|C:0|" %
		(position, stage)).ljust(100, b"\0")


def pass_with_trace(pair, view, traces):
	for trace in traces:
		trace.disk.m.inputs[DMA] = Register(trace.transfer)
	with boundaries(pair) as hits:
		pair.original.cpu.ctl_flush_tb()
		run(view, hits)
	a, b = traces
	require(a.calls == b.calls and a.snapshots == b.snapshots)
	return a.calls


def save(disk, view, stage, fail=None):
	pair = disk.pair
	m = pair.original
	cursor = m.read(POSITION)
	height = floating(stage+0.25)
	pair.write(CURRENT+8, height)
	pair.write(PAUSED, 1, 1)
	traces = [Trace(d, fail) for d in disk.media]
	calls = disk.call(pass_with_trace, view, traces)
	require(m.read(SAVED_Z) == height and m.read(POSITION) == m.read(FILE+OFFSET) == cursor)
	require([i for i, t in enumerate(calls) if t[-1]] == ([] if fail is None else [fail]))
	# The stock writer consumes a change in Z even on failure. No second
	# attempt occurs without another change.
	before = len(disk.media[0].transfers)
	loop_pass(disk, view)
	require(len(disk.media[0].transfers) == before)
	pair.write(PAUSED, 0, 1)
	return calls, list(zip(*(trace.snapshots for trace in traces)))


def begin(pair, view, clusters, kind, start, stage):
	disk = Session(pair, kind, clusters, 2, 2048)
	require(disk.call(mkdir, FOLDER) == 0)
	job = b"\n"*start+b"".join(MOVES)+b"M106 S73\n"
	write_file(disk, JOB, job, True)
	pair.write(MIRROR+PROBE, MAGIC)
	pair.write(MIRROR+VERSION, VERSION_ID)
	record(pair, 0xa7, start, path=JOB, tools=1)
	chips = {m: m.cpu.mem_read(MIRROR, SIZE) for m in pair.machines}
	m = boot(pair, disk, chips, 1, 0x61, "menu_06")
	enable(pair)
	pair.write(SAVED_Z, m.read(CURRENT+8))
	pair.write(FIRST, 0, 1)
	pair.write(FIRST+12, floating(211.5))
	pair.write(BED+12, floating(56.75))
	pair.write(0x2000202a, 140, 1)
	pair.write(TIME, pack("<HB", 14, 59))
	pair.write(0x200020c4, floating(2700))
	for index in range(1, stage+1):
		loop_pass(disk, view)
		require(m.read(FILE+OFFSET) == start+STEP[index])
		if index < stage:
			save(disk, view, index)
	require(chips[m][0x44c] == 0xa7)
	root = disk.data if m.read(VOLUME, 1) == 3 else m.read(VOLUME+40)
	return disk, chips, root


def contents(disk, blocks, root):
	# Derive the expected visible file from the persisted root entry,
	# independently of the in-RAM file object and the restarted loader.
	table = blocks[root]
	for index in range(0, 512, 32):
		if not table[index]:
			break
		if table[index:index+11] != ROOT_NAME:
			continue
		size, = unpack_from("<I", table, index+28)
		if size == 0:
			return b""
		require(size == 100)
		cluster, = unpack_from("<H", table, index+26)
		require(cluster >= 2)
		return blocks[disk.data+2*(cluster-2)][:size]
	return None


def restart(disk, chips, root, images, start):
	pair = disk.pair
	m = pair.original
	payload = contents(disk, images[0], root)
	stage = 0
	if payload:
		stage, = [i for i in (1, 2) if payload == line(start+STEP[i], i)]
	for medium, blocks in zip(disk.media, images):
		medium.blocks = dict(blocks)
		medium.fail = None
	copy = {device: bytearray(data) for device, data in chips.items()}
	boot(pair, disk, copy, 1, 0x7d, "menu_06")
	position = start+STEP[stage]
	require(m.read(POSITION) == position and m.read(RECORD+36) == position)
	require(m.read(RECORD, 1) == (0xa7 if payload is None else 0xa8))
	if payload is not None:
		require(m.read(AXES) == floating((11, 21, 31)[stage]))
	if stage:
		require(m.read(CURRENT+8) == floating(stage+0.25))
	status = disk.call(opened, PFT, file=OTHER)
	require(status == (4 if payload is None else 0))
	if not status:
		disk.call(read, payload, 120, file=OTHER)
		disk.call(close, OTHER)
	disk.call(close)
	require(not m.read(HANDLE) and not m.read(LOCKS))
	return "missing" if payload is None else "empty" if not payload else "first" if stage == 1 else "second"


def exercise(pair, view, clusters, kind, start, stage):
	disk, chips, root = begin(pair, view, clusters, kind, start, stage)
	calls, images = save(disk, view, stage)
	fat32 = pair.original.read(VOLUME, 1) == 3
	if stage == 1:
		# The first directory write publishes an empty file. The second
		# publishes its allocated cluster and length.
		operations = [(False, root), (True, root), (False, disk.first), (True, calls[3][1]),
			(True, disk.first), (True, disk.first+disk.width), (False, root), (True, root)]
		require(calls[3][1] > disk.data)
		if fat32:
			operations.append((True, pair.original.read(VOLUME+20)))
	else:
		operations = [(False, root)] if fat32 else []
		operations += [(False, calls[-2][1]), (True, calls[-2][1]), (True, root)]
	require([call[:2] for call in calls] == operations)
	require(len(images) == 1+sum(call[0] for call in calls))
	# Test interruption before the first write and after each acknowledged
	# sector. Reads alone do not modify the persistent card.
	path = [restart(disk, chips, root, blocks, start) for blocks in images]
	if stage == 1:
		require(path == ["missing"]+["empty"]*4+["first"]*(1+fat32))
	else:
		require(path == ["first", "second", "second"])
	errors = []
	for ordinal, expected in enumerate(calls):
		disk, chips, root = begin(pair, view, clusters, kind, start, stage)
		faults, states = save(disk, view, stage, ordinal)
		require(faults[:ordinal] == calls[:ordinal] and faults[ordinal][:-1] == expected[:-1])
		errors.append(restart(disk, chips, root, states[-1], start))
	if stage == 1:
		# The secondary FAT and FSInfo writes do not decide success.
		require(errors == ["missing"]+["empty"]*4+["first", "empty", "empty"]+["first"]*fat32)
	else:
		require(errors == ["first"]*(2+fat32)+["second"])


def verify(pair):
	with mapped_input(pair), pair.intercept(*LINKED, "language_labels", "menu_30"):
		with section(pair, 0x1047c, "loop_after_scan") as view:
			for clusters, kind, stage in product((1000, 5000, 90000), (0, 2), (1, 2)):
				exercise(pair, view, clusters, kind, 497 if kind == 0 else 1022, stage)
