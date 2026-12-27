"""Exercise the application file selection, transfer and FAT renames offline."""
from contextlib import contextmanager
from itertools import product
from random import Random

import unicorn as uc

from machine import FLASH, require
from sd_blocks import LOCKS, header
from sd_files import link
from sd_names import NAME_SERVICES, conversion, short_entry, long_entries
from sd_open import prepare, opened, read, close
from sd_browser_start import mock_calls
from transfer_buffer import BASE, serial_ready
from transfer_packet import TICKS, clock, queue
from transfer_serial import clock_setup
from transfer_update import JOB, SIZE, OFFSET, PHASE, LIMIT, ERROR, SYNC, Peer
from transfer_update import wire, stack_reads, ack, begin_frame, data_frame

NAMES = ("MksWifi.bin", "MksWifi_Web.bin", "MksWifi_WebView.bin")
CURRENT = ("MKS_WIFI_CUR", "MKS_WIFI_CUR", "MKS_WEB_CONTROL_CUR")
SCREENS = {"menu_clear": 0, "dialog_screen": 1, "menu_back": 0}


@contextmanager
def ticks(pair, start=0xffffff10, step=250):
	values = {m: start for m in pair.machines}

	def sample(cpu, pc, size, m):
		m.write(TICKS, values[m])
		m.events.append(("ticks", TICKS, 4, values[m]))
		values[m] = (values[m]+step) & 0xffffffff

	hooks = []
	try:
		for m, pc in zip(pair.machines, (FLASH+0x2a500, pair.entries["q5_tick_count"])):
			hooks.append((m, m.cpu.hook_add(uc.UC_HOOK_CODE, sample, m, pc, pc)))
		yield
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)


def fixture(pair, files, ready=20, error=0, failure=None):
	pair.reset()
	clock_setup(pair)
	pair.call("serial_init")
	serial_ready(pair)
	queue(pair, b"Q"*ready, 1019)
	pair.write(JOB, bytes(0x250))
	pair.write(ERROR, error, 1)
	pair.write(BASE+0xb0c, b"\x10\x01")
	fat = bytearray(512)
	root = b""
	sectors = {75: bytes(512)}
	for i, (name, data) in enumerate(files.items()):
		alias = f"MKSUPD~{i+1}BIN".encode()
		cluster = 2+i if data else 0
		root += long_entries(name, alias)+short_entry(alias, cluster, len(data))
		if data:
			require(len(data) <= 2048)
			link(fat, 2, cluster, 0xffff)
			for j in range(4):
				sectors[76+4*i+j] = data[512*j:512*j+512].ljust(512, b"\0")
	require(len(root) <= 512)
	sectors[74] = root.ljust(512, b"\0")
	sectors[10] = sectors[42] = bytes(fat)
	card = prepare(pair, header(size=4), sectors, fail=failure)
	stack_reads(pair)
	conversion(pair)
	mock_calls(pair, SCREENS, {})
	return card


def run(pair, image=None, replies=(), expected=b"", status=0):
	peer = Peer(pair, replies, start=0xfffffff8, increment=10)
	with ticks(pair), clock(pair, peer.tick):
		if image is None:
			pair.call("wifi_startup", limit=4000000)
		else:
			ret = pair.call("wifi_update", image, results=1, limit=4000000)
			require(ret == (status & 0xffffffff))
	m = pair.original
	require(wire(m) == expected and peer.ends[m] == 2*len(replies))
	require(m.read(PHASE, 1) == 0 and not m.read(LOCKS))
	if image is None:
		require(not m.read(BASE+0xb0c, 2))
	else:
		require(m.read(LIMIT) == 9)
	return [e for e in m.events if e[0] in SCREENS]


def exchange(image, data):
	offset = 0x100000 if image == 2 else 0
	answers = [ack(8), ack(2)]
	transmitted = SYNC+begin_frame(offset, len(data))
	for i in range(0, len(data), 1024):
		answers.append(ack(3))
		transmitted += data_frame(i//1024, data[i:i+1024])
	return answers, transmitted


def selected(pair, rng):
	for image in (3, 4, 255, 0xffffffff):
		fixture(pair, {})
		run(pair, image, status=-1)
	for image, old, found in product(range(3), (0, 1, 255), (False, True)):
		fixture(pair, {NAMES[image]: b""} if found else {}, error=old)
		run(pair, image, status=-1 if old else 0)
		require(pair.original.read(ERROR, 1) == old)
	for image in range(3):
		fixture(pair, {}, error=2)
		pair.write(PHASE, 5, 1)
		run(pair, image, status=-1)
	for image, size in product(range(3), (1, 511, 512, 1024, 1025, 1517, 2048)):
		data = rng.randbytes(size)
		fixture(pair, {NAMES[image]: data}, error=5)
		run(pair, image, *exchange(image, data))
		m = pair.original
		require(m.read(SIZE) == size and m.read(OFFSET) == (0x100000 if image == 2 else 0))
		require(m.read(ERROR, 1) == 0)

	for image, ready in product(range(3), (0, 1, 19)):
		fixture(pair, {NAMES[image]: b"abc"}, ready=ready, error=1)
		run(pair, image, status=-1)
		require(pair.original.read(ERROR, 1) == 1)


def startup(pair):
	fixture(pair, {})
	require(not run(pair))
	for image, ready in product(range(3), (0, 1, 19)):
		fixture(pair, {NAMES[image]: b"abc"}, ready=ready)
		require(not run(pair))
	for image, old, success in product(range(3), (False, True), (False, True)):
		data = b"test"*130
		files = {name: data for name in NAMES[image:]}
		if old:
			files[CURRENT[image]] = b"previous"
		original = fixture(pair, files)
		root = original[74]
		answers, sent = exchange(image, data)
		if not success:
			answers = [ack(8), b"?"]
			sent = sent[:len(SYNC)+len(begin_frame(0x100000 if image == 2 else 0, len(data)))]
		events = run(pair, replies=answers, expected=sent)
		require(events == [("menu_clear",), ("dialog_screen", 4 if image == 2 else 3), ("menu_back",)])
		if success:
			require(opened(pair, b"1:/"+NAMES[image].encode()) == 4)
			require(opened(pair, b"1:/"+CURRENT[image].encode()) == 0)
			read(pair, data, 1024)
			close(pair)
		else:
			require(original[74] == root)

	for image in range(3):
		card = fixture(pair, {NAMES[image]: b"x"*1024}, failure=("read", 76))
		root = card[74]
		expected = SYNC+begin_frame(0x100000 if image == 2 else 0, 1024)
		run(pair, replies=[ack(8), ack(2)], expected=expected)
		require(card[74] == root and pair.original.read(ERROR, 1) == 4)


def verify(pair):
	with pair.intercept(*NAME_SERVICES, *SCREENS):
		selected(pair, Random(0x4e584))
		startup(pair)
