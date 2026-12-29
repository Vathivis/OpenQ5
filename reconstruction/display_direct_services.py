"""Run four C file operations without a dispatcher, provider, or image of the printer."""
from collections import Counter

from machine import require
from reports import output
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_browser_page import COUNT, CURSOR, NAMES, PATH, ROWS, STATE, TYPES
from sd_card import RESP, STATUS, reg
from sd_files import FILE, POSITION
from sd_independent import Files, Independent
from sd_names import long_entries, short_entry
from sd_position import ACTIVE, MOUNTED, OFFSET
from sd_power import OK
from sd_receiver_retry import Media
from sd_reopen import SELECTED, STATUS as PRINTING
from sd_uart_upload import cards
import uart

ARG, TIMER = 0x20004500, 0x2000c828
LENGTH, HISTORY, NEXT = FILE+0x45c, FILE+0x8f0, FILE+0x940
LABEL, ALIAS = b"Bench cube.gcode", b"BENCHC~1.GCO"
FULL, SHORT = b"1:/"+LABEL, b"1:/"+ALIAS
MISSING = b"1:/ABSENT.GCO"
BEGIN, END = b"Begin file list\r\n", b"End file list\r\n"


def volume(pair, clusters):
	fs = Files(pair, clusters, 2, 1, 0)
	disk = fs.disks[0]
	root = fs.first+2*fs.width
	start = 3 if fs.fat == 3 else 2
	alias = b"BENCHC~1GCO"
	data = short_entry(b"README  TXT", 0, 0)+long_entries(LABEL.decode(), alias)
	data += short_entry(alias, start, 5)+short_entry(b"TINY    G  ", 0, 0)
	disk.blocks[root] = data.ljust(512, b"\0")
	disk.blocks[fs.data+start-2] = b"M105\n".ljust(512, b"\0")
	# The volume slot is registered but unmounted. The linked C code must
	# identify the card and parse its boot sector before reading the root.
	pair.write(VOLUMES+4, VOLUME)
	uart.configure(pair)
	return fs, root, start


def exercise(sections, names, clusters, counts):
	pair = Independent(sections, {k: v & ~1 for k, v in names.items()})
	fs, root, cluster = volume(pair, clusters)
	m, disk = fs.m, fs.disks[0]
	original = dict(disk.blocks)

	def call(name, *args, fail=None):
		symbol = "openq5_"+name
		require(names[symbol] & 1)
		if isinstance(args[-1], bytes):
			m.write(ARG, args[-1]+b"\0")
			args = (*args[:-1], ARG)
		counts[name] += 1

		def run(p):
			return m.run(p.entries[symbol], args, list(range(13)), int(name != "browse"), 3000000, 0)

		if not m.read(VOLUME, 1):
			require(fail == (False, root))
			with cards(pair, [Media(disk, "persistent", root)]):
				return run(pair)
		return fs.call(run, fail=fail)

	# Fail the first root read in each of the four operations. The
	# ordinary browser reports END for a read error. A retry must work.
	m.write(PATH, b"1:\0")
	fault = (False, root)
	require(call("list_files", b"1:", fail=fault) == (0,) and output(m) == BEGIN+END)
	require(m.read(VOLUME, 1) == fs.fat)
	reg(pair, STATUS, OK)
	reg(pair, RESP, 0x900)
	call("browse", 0, fail=fault)
	require(m.read(STATE, 1) == 2 and not m.read(ROWS, 1))
	require(call("select_job", FILE, FULL, fail=fault) == (0,))
	require(call("start_named", FILE, ALIAS, fail=fault) == (0,))
	require(disk.transfers[-4:] == [(False, root, 1, True)]*4)
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(PRINTING, 1))
	require(call("list_files", b"1:") == (1,))
	require(output(m) == BEGIN+b"README.TXT\r\n"+LABEL+b"\r\nTINY.G\r\n"+END)
	require(call("list_files", MISSING) == (0,) and not output(m))

	for reverse, order in enumerate(((0, 1, 2, 3), (2, 1, 0))):
		m.write(ROWS, 0, 1)
		m.write(NAMES, b"\x55"*1000)
		m.write(TYPES, b"\x55"*5)
		for index, result in zip(order, (1, 1, 2) if reverse else (0, 1, 1, 2), strict=True):
			m.write(CURSOR, index)
			call("browse", reverse)
			require(m.read(STATE, 1) == result and not m.read(COUNT))
		rows = tuple(m.string(NAMES+i*200) for i in range(5))
		blank = (b"",)*3
		expected = blank+(b"1:/TINY.G", FULL) if reverse else (FULL, b"1:/TINY.G")+blank
		require(rows == expected and m.read(ROWS, 1) == 2 and not m.read(TYPES, 5))

	def reader(path, active):
		require(m.read(FILE) == m.read(LOCKS) == VOLUME and m.read(LOCKS+10, 2) == 1)
		require(m.read(FILE+12) == m.read(LENGTH) == 5 and m.read(FILE+16) == cluster)
		require(m.read(POSITION) == m.read(FILE+OFFSET) == 0 and m.read(FILE+MOUNTED, 1))
		require(m.read(FILE+ACTIVE, 1) == m.read(PRINTING, 1) == m.read(TIMER+5, 1) == active)
		require(m.string(SELECTED) == path)

	require(call("select_job", FILE, FULL) == (1,))
	reader(FULL, 0)
	require(call("select_job", FILE, MISSING) == (0,))
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(LENGTH) and not m.string(SELECTED))
	# A dialog can retry with the same argument. Preserve its caption.
	m.write(SELECTED, MISSING+b"\0")
	require(call("select_job", FILE, SELECTED) == (0,) and m.string(SELECTED) == MISSING)
	elapsed = b"\x03\0\x02\x01\x05\0"
	m.write(TIMER, elapsed)
	require(call("start_named", FILE, b"2:/TINY.G") == (0,))
	require(m.cpu.mem_read(TIMER, 6) == elapsed and not m.read(PRINTING, 1))
	require(call("start_named", FILE, ALIAS) == (1,))
	reader(SHORT, 1)
	require(m.read(NEXT) == HISTORY and not m.read(TIMER, 5))
	m.write(TIMER+3, 17, 1)
	require(call("start_named", FILE, b"TINY.G") == (0,))
	require(call("select_job", FILE, b"1:/TINY.G") == (0,))
	reader(SHORT, 1)
	require(m.read(TIMER+3, 1) == 17 and disk.blocks == original)
	require(not any(write for write, *_ in disk.transfers) and not m.handlers and not m.boundary_hits)
	counts.update(cards=1, crc_failures=4, reads=len(disk.transfers))


def verify(sections, names):
	counts = Counter()
	for clusters in (1000, 5000, 90000):
		exercise(sections, names, clusters, counts)
	return dict(counts)
