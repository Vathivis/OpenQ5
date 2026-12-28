"""Restart from the actual SD writer's sectors and retain the independent EEPROMs."""
from itertools import product
from struct import pack

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_card import RESP, STATUS as SD_STATUS, reg
from sd_config_defaults import CURRENT as VERSION_ID, MAGIC, MIRROR, PROBE, VERSION
from sd_files import DONE, FILE, POSITION
from sd_init import Card, command_list
from sd_main_loop import SAVED_Z, TIME, boundaries, section, setup
from sd_media import FOLDER, PATH as JOB, Session, direct
from sd_mkdir import mkdir
from sd_open import SECOND as OTHER, close, opened, read
from sd_position import (ACTIVE, AXES, BED, CONFIG, CURRENT, FIRST, HEATERS, MOUNTED,
	OFFSET, RECORD, SECOND, floating, record)
from sd_power import OK
from sd_print_inputs import STATE
from sd_print_link import LINKED, SPEED, advance
from sd_reads import BUF
from sd_receiver_retry import Media
from sd_reopen import SELECTED
from sd_resume_file import PATH, SCALE, TOOL
from sd_resume_link import CONSOLE, GOOD, MOVE, RX, TRAILER, mapped_input, write_file
from sd_scan import HEAD, PENDING, SLOT, output, text
from sd_startup_link import SIZE, start
from sd_startup_resume import display, main_section as late_section, run as startup
from startup_test import constructor_boundary
from transfer import DATA, STATUS

PFT = b"1:/mks_pft.sys"
HOME = b"G28\n"


def eeprom(pair, chips):
	def load(m, addr, dst, count, _):
		require(0 < count <= SIZE-addr)
		if count == 256:
			require(dst == MIRROR+addr)
		else:
			require(count == 4 and addr in (0x461, 0x470))
		data = bytes(chips[m][addr:addr+count])
		m.write(dst, data)
		m.events.append(("load", addr, count, data))

	def store(m, addr, src, count, _):
		require(0x44c <= addr <= 0x49a and count in (1, 2, 4))
		data = bytes(m.cpu.mem_read(src, count))
		chips[m][addr:addr+count] = data
		m.events.append(("store", addr, count, data))

	pair.mock("nv_read", load)
	pair.mock("nv_write", store)


def reset(pair, chips, kind, fill):
	pair.reset(bytes([fill])*65536)
	with constructor_boundary(pair, extra_frame=8) as hits:
		pair.call("load_runtime", 0, limit=600000)
		require(hits == [0x730f0, 0x730f4, 0x730f8])
	m = pair.original
	require(m.string(PATH) == PFT and m.string(SELECTED) == b"notValid")
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(VOLUME))
	require(m.read(HEAD+6, 1) == 0xff and m.read(0x200028b4, 1) == 1)
	# Independent board entry. Only the two mapped constructors ran.
	eeprom(pair, chips)
	pair.feed(STATUS, [2, 1])
	pair.feed(DATA, [0x5a])
	card = Card(kind)
	card.identify()
	card.select()
	card.wide()
	card.feed(pair)
	start(pair, card, chips[m][0x44c])
	require(m.cpu.mem_read(MIRROR, SIZE) == chips[m] == chips[pair.rewrite])
	require([e[1] for e in m.events if e[0] == "load"] == list(range(0, SIZE, 256)))


def mount(pair, disk, view, end):
	# A fresh application frame at the recovery call. The card still has
	# the bytes written before reset. It is identified again on first open.
	require(pair.machines == view.machines)
	cards = [Media(medium, "byte", None) for medium in disk.media]
	hooks = []
	try:
		for card in cards:
			hooks.append((card.disk.m.cpu, card.attach(pair)))
		startup(view, end)
	finally:
		for cpu, hook in hooks:
			cpu.hook_del(hook)
			cpu.ctl_flush_tb()
	for card in cards:
		require(card.starts == 1 and not card.hits and not any(card.replies.values()))
		cmds = command_list(e for e in card.disk.m.events if len(e) == 4)
		require(cmds[:len(card.card.commands)] == card.card.commands)


def boot(pair, disk, chips, tools, fill, screen):
	reset(pair, chips, disk.media[0].kind, fill)
	m = pair.original
	# These are explicit inputs to the late startup frame, independent of
	# the missing configuration and printer setup paths.
	require(pair.call("volume_register", 1, VOLUME, results=1) == 0)
	pair.write(FILE+MOUNTED, 1, 1)
	pair.write(HEATERS, pack("<II", FIRST, SECOND))
	pair.write(CONFIG+0x74, bytes((tools, 1)))
	pair.write(TOOL, FIRST)
	pair.write(SCALE, floating(80))
	pair.write(CONSOLE+16, RX)
	reg(pair, SD_STATUS, OK)
	reg(pair, RESP, 0x900)
	display(pair)
	output(pair)
	view, end = late_section(pair)
	disk.call(mount, disk, view, end)
	require([e[1] for e in m.events if e[0] == "display"] == ["language_labels", screen])
	require(chips[m] == chips[pair.rewrite] == m.cpu.mem_read(MIRROR, SIZE))
	require(not m.read(FILE+ACTIVE, 1) and not m.read(PENDING, 1))
	if screen == "menu_06":
		require(m.read(FILE) == VOLUME and m.read(LOCKS) == VOLUME and m.string(SELECTED) == JOB)
		require(b"File selected" in text(m) and m.read(POSITION) == m.read(FILE+OFFSET))
	else:
		require(not m.read(FILE) and not m.read(LOCKS))
	return m


def enable(pair):
	# Enable processing at the next independent mapped loop section.
	setup(pair, False)
	for m in pair.machines:
		del m.handlers["q5_receive_commands"]
	pair.write(STATE, 1, 1)


def loop_pass(disk, view):
	# Main and the independent loop use different frames at the same BL.
	# Install the loop boundary only while running that frame.
	with boundaries(disk.pair) as hits:
		disk.pair.original.cpu.ctl_flush_tb()
		advance(disk, view, hits)


def check(pair, view, clusters, kind, tools, offset, locked):
	disk = Session(pair, kind, clusters, 2, 2048)
	require(disk.call(mkdir, FOLDER) == 0)
	job = b"\n"*offset+HOME+SPEED+b"\n"+MOVE+TRAILER
	write_file(disk, JOB, job, True)
	pair.write(MIRROR+PROBE, MAGIC)
	pair.write(MIRROR+VERSION, VERSION_ID)
	record(pair, 0xa7, offset, path=JOB, tools=tools)
	chips = {m: m.cpu.mem_read(MIRROR, SIZE) for m in pair.machines}

	m = boot(pair, disk, chips, tools, 0x55, "menu_06")
	require(m.read(POSITION) == offset and m.read(RECORD, 1) == 0xa7)
	enable(pair)
	pair.write(SAVED_Z, m.read(CURRENT+8))
	loop_pass(disk, view)
	saved = offset+len(HOME)
	require(m.read(POSITION) == saved and ("dispatch_g", SLOT) in m.events and m.read(SLOT+8, 2) == 28)
	# The writer saves the position before the next command is consumed.
	pair.write(FIRST, 1, 1)
	pair.write(FIRST+12, floating(212.5))
	pair.write(SECOND+12, floating(45))
	pair.write(BED+12, floating(56.75))
	pair.write(0x2000202a, 140, 1)
	pair.write(TIME, pack("<HB", 14, 59))
	pair.write(CURRENT+8, floating(7.25))
	pair.write(0x200020c4, floating(2700))
	loop_pass(disk, view)
	restart = saved+len(SPEED)+1
	require(m.read(POSITION) == restart and ("dispatch_m", SLOT) in m.events)
	require(m.read(SAVED_Z) == floating(7.25))
	line = b"P:%d|T0:212.50|" % saved
	if tools == 2:
		line += b"T1:45.00|"
	line += b"B:56.75|FanSp:140|h:14|m:59|Z:7.25|F:2700.00|C:1|"
	require(disk.call(opened, PFT, file=OTHER) == 0)
	disk.call(read, line.ljust(100, b"\0"), 120, file=OTHER)
	disk.call(close, OTHER)
	require(m.read(FILE) == VOLUME and chips[m][0x44c] == 0xa7)

	# No file close before the restart. Lose the job object, cached sector
	# and all RAM, then reload the EEPROM and remount the same SD sectors.
	boot(pair, disk, chips, tools, 0xcc, "menu_06")
	require(m.read(RECORD, 1) == 0xa8 and m.read(RECORD+36) == saved)
	require(m.read(POSITION) == restart and m.read(CURRENT+8) == floating(7.25))
	require(tuple(m.read(AXES+i) for i in (0, 4, 12)) == GOOD)
	require(m.read(AXES+16) == floating(2700) and m.read(FIRST+12) == floating(212))
	require(m.read(BED+12) == floating(56) and m.read(0x2000202a, 1) == 140)
	if tools == 2:
		require(m.read(SECOND+12) == floating(45))
	require(m.read(TIME, 2) == 14 and m.read(TIME+2, 1) == 59)
	enable(pair)
	loop_pass(disk, view)
	require(m.read(POSITION) == restart+len(MOVE)+1 and ("dispatch_g", SLOT) in m.events)
	if locked:
		require(disk.call(opened, PFT, file=OTHER) == 0)
	loop_pass(disk, view)
	require(m.read(POSITION) == len(job) and ("dispatch_g", SLOT) in m.events)
	loop_pass(disk, view)
	require(b"Done printing file" in text(m) and chips[m][0x44c] == chips[pair.rewrite][0x44c] == 0xa9)

	# A remaining record, if locked at unlink, is found before main checks
	# the completion marker. The third boot uses the actual retained bytes.
	boot(pair, disk, chips, tools, 0x7e, "menu_06" if locked else "menu_01")
	if locked:
		require(m.read(RECORD, 1) == 0xa8 and m.read(POSITION) == restart)
		disk.call(close)
	else:
		require(m.read(RECORD, 1) == 0xa9 and disk.call(opened, PFT) == 4)
	require(disk.call(opened, JOB) == 0)
	require(disk.call(direct, "file_read", len(job)) == 0 and m.read(DONE) == len(job))
	require(m.cpu.mem_read(BUF, len(job)) == job)
	disk.call(close)
	require(not m.read(LOCKS))


def verify(pair):
	with mapped_input(pair), pair.intercept(*LINKED, "language_labels", "menu_30"):
		with section(pair, 0x1047c, "loop_after_scan") as view:
			for args in product((1000, 5000, 90000), (0, 2), (1, 2), (0, 507, 1022), (False, True)):
				check(pair, view, *args)
