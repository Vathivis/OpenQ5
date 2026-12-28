"""Run the diagnostic screen's file test on real FAT and simulated DMA sectors."""
from contextlib import ExitStack, nullcontext
from itertools import product
from struct import pack

from display_diagnostics_test import DIAG, FILE as HANDLE, FORMATS, SERVICES, inputs
from display_dispatch_test import dispatch, setup
from display_leveling import MENU, PAGE
from display_print_test import draw, sensors
from display_rates_test import value_fixture
from machine import FLASH, require
from sd_blocks import LOCKS, VOLUME
from sd_files import FILE
from sd_independent import Files, initialize
from sd_media import Register
from sd_open import opened
from sd_reads import DMA
from sd_receiver_retry import Media
from sd_restart_fault import Trace
from sd_uart_upload import cards

PATH = b"1:/mks_test.txt"
PAYLOAD = b"SD TEST!"
OLD = b"earlier test file\n"
WRITTEN = DIAG+0x4c
FILES = ("file_open", "file_write", "file_close", "fat_unlink")
DISPLAY = {name: n for name, n in SERVICES.items() if name not in FILES}
DENIED = ("locked", "readonly", "unregistered")
UNCHANGED = 0xeeeeeeee


def plan(fs, mode):
	"""Ordered sector operations for a successful diagnostic, including both FATs."""
	if mode in DENIED:
		return []
	fat, copy = fs.first, fs.first+fs.width
	wide = fs.fat == 3
	root = fs.data if wide else fs.data-2
	data = fs.data+(32 if wide else fs.size)
	steps = []
	if mode == "mount":
		steps.extend([("mbr", False, 0), ("boot", False, 2048)])
		if wide:
			steps.append(("info", False, 2049))
		steps.append(("open", False, root))
	if mode == "old":
		steps.extend([("preserve", False, data), ("write", True, data)])
	else:
		steps.extend([("create", True, root), ("allocate", False, fat)])
		if mode != "full":
			steps.extend([("write", True, data), ("link", True, fat), ("mirror", True, copy)])
		steps.append(("refresh", False, root))
	steps.append(("close", True, root))
	if wide and mode != "old":
		steps.extend([("save_info", True, 2049), ("reopen", False, root)])
	steps.append(("remove", True, root))
	if mode != "full":
		steps.extend([("chain", False, fat), ("free", True, fat), ("duplicate", True, copy)])
	if wide:
		steps.append(("release_info", True, 2049))
	return steps


def check_result(mode, fault, report, visible):
	"""Return the file contents expected on a cold mount, or None for a missing file."""
	refused = mode in DENIED or fault in ("mbr", "boot", "open")
	short = mode == "full" or fault in ("preserve", "create", "allocate")
	stuck = fault in ("write", "link", "refresh", "close")
	written = UNCHANGED if refused else (0 if short else len(PAYLOAD))
	require(report == ([0x42b28 if refused else 0x42b20], written, stuck, stuck or mode == "locked"),
		mode, fault, report)
	overwritten = PAYLOAD+OLD[len(PAYLOAD):]
	sector = overwritten if mode == "old" else PAYLOAD.ljust(len(OLD), b"\0")
	require(visible == ([] if refused or short or fault == "write" else [sector]), mode, fault, visible)
	if mode in ("locked", "readonly") or (mode == "old" and fault == "write"):
		return OLD
	if mode == "old" and fault in ("close", "remove"):
		return overwritten
	if stuck or fault in ("create", "allocate"):
		return b""
	if fault in ("reopen", "remove"):
		return PAYLOAD
	return None


def diagnostic(pair, traces, mount):
	media = [Media(t.disk, "byte", None) for t in traces]
	start = cards(pair, media) if mount else nullcontext()
	with start, value_fixture(pair, DISPLAY, FORMATS), dispatch(pair), ExitStack() as stack:
		for trace in traces:
			m = trace.disk.m
			m.inputs[DMA] = Register(trace.transfer)
			stack.callback(m.cpu.hook_del, m.trace_writes(DIAG, 13))
		pair.mock("draw_text_at", draw)
		fault = traces[0].fail
		pins = inputs(pair, 0 if fault is None else 1 << (fault % 7))
		pair.call("menu_30", limit=4000000)
		events = pair.original.events
		require([e for e in events if e[0] == "write" and DIAG <= e[1] < DIAG+13] == pins)
	a, b = traces
	require(a.calls == b.calls and a.snapshots == b.snapshots)
	return a.calls


def exercise(pair, clusters, kind, mode, fail=None):
	fs = Files(pair, clusters, kind, 2, 2048)
	m = fs.m
	if mode == "mount":
		initialize(pair, 0x5b)
	else:
		fs.start(0x5b)
	root = fs.data if fs.fat == 3 else m.read(VOLUME+40)
	if mode in ("old", "readonly", "locked"):
		require(fs.call(opened, PATH, 7) == 0)
		fs.write(OLD)
		fs.close()
		if mode == "readonly":
			for disk in fs.disks:
				block = bytearray(disk.blocks[root])
				block[block.index(b"MKS_TESTTXT")+11] |= 1
				disk.blocks[root] = bytes(block)
		fs.start(0xa6)
		if mode == "locked":
			require(fs.call(opened, PATH) == 0)
	if mode == "unregistered":
		require(pair.call("volume_register", 1, 0, results=1) == 0)
	require(m.string(DIAG+0x38) == PATH and m.string(DIAG+0x50) == PAYLOAD)
	pair.write(WRITTEN, UNCHANGED)
	setup(pair, 3)
	sensors(pair)
	pair.write(0x2000ae38, pack("<IB3x", 817, 0))
	pair.write(MENU+0x32, 1, 1)
	pair.write(MENU+1, 1, 1)
	traces = [Trace(disk, fail) for disk in fs.disks]
	calls = fs.call(diagnostic, traces, mode == "mount")
	steps = plan(fs, mode)
	fault = steps[fail][0] if fail is not None else None
	# After a fault the cleanup path can change. Check the prefix through that transfer.
	end = len(steps) if fail is None else fail+1
	require([i for i, t in enumerate(calls) if t[-1]] == ([] if fail is None else [fail]))
	require([(w, s) for w, s, _, _ in calls[:end]] == [(w, s) for _, w, s in steps[:end]],
		mode, steps, calls)
	if fail is None:
		require(len(calls) == end)
	require(m.read(PAGE, 1) == 30 and m.read(MENU+0x32, 1) == 2)
	screen = [e[1]-FLASH for e in m.events if e[0] == "draw" and e[2:] == (0, 100)]
	report = screen, m.read(WRITTEN), bool(m.read(HANDLE)), bool(m.read(LOCKS))
	visible = [data[:len(OLD)] for data in fs.disks[0].blocks.values() if data.startswith(PAYLOAD)]
	expected = check_result(mode, fault, report, visible)
	fs.start(0x7d)
	require(fs.call(opened, PATH) == (4 if expected is None else 0), mode, fault)
	if expected is not None:
		require(m.read(FILE+12) == len(expected))
		fs.read(expected)
		fs.close()
	return end


def verify(pair):
	for kind in (0, 2):
		exercise(pair, 1, kind, "full")
	for clusters, kind, mode in product((1000, 5000, 90000), (0, 2), ("mount", "new", "old", *DENIED)):
		count = exercise(pair, clusters, kind, mode)
		if mode in ("mount", "old"):
			for fail in range(count):
				exercise(pair, clusters, kind, mode, fail)
