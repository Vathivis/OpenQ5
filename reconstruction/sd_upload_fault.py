"""Compare the upload report with the actual directory after each SD DMA error."""
from itertools import product
from random import Random

from machine import require
from sd_blocks import LOCKS, VOLUME
from sd_files import FILE
from sd_open import close
from sd_receiver_retry import Media
from sd_restart_fault import Trace
from sd_resume_link import write_file
from sd_uart_upload import UI, foreground, interrupt, prepare, reread
from transfer_buffer import PORT, USART
from transfer_poll import MODE, packets
from transfer_serial import port_value
from transfer_status import STATE
from transfer_upload import BYTES, FAILED, RESULT, SCREENS, UPLOAD, start

PATH = b"1:/A.GCO"
OLD = b"x"*1250
DATA = Random(0x2bd40).randbytes(1025)
BLOCKS = packets(DATA, 512)
CLOSE_FAILURES = ("tail", "link", "reload", "commit")


class Fault(Media):
	def __init__(self, medium, ordinal):
		super().__init__(medium, "byte", None)
		self.trace = Trace(medium, ordinal)

	def transfer(self):
		return self.trace.transfer()


def plan(disk, old, baseline):
	m = disk.pair.original
	large = m.read(VOLUME, 1) == 3
	root = disk.data if large else m.read(VOLUME+40)
	fat, copy = disk.first, disk.first+disk.width
	ops = [("mbr", False, 0), ("partition", False, 2048)]
	if large:
		ops.append(("read_info", False, 2049))
	ops.append(("root", False, root))
	if old:
		ops.extend([("truncate", True, root), ("old_fat", False, fat), ("release", True, fat),
			("release_copy", True, copy), ("reopen", False, root)])
	else:
		ops.append(("create", True, root))
	ops.append(("allocate", False, fat))
	first = baseline[len(ops)][1]
	require(first > disk.data)
	ops.extend([("first", True, first), ("second", True, first+1), ("tail", True, first+2),
		("link", True, fat), ("mirror", True, copy), ("reload", False, root), ("commit", True, root)])
	if large:
		ops.append(("write_info", True, 2049))
	require(baseline == [(write, sector, 1, False) for _, write, sector in ops])
	return [name for name, _, _ in ops]


def outcome(fault, old):
	# Number of accepted DMA packets, protocol result and visible content.
	if fault in ("mbr", "partition", "root", "truncate"):
		return 0, 2, OLD if old else None
	if fault in ("old_fat", "release", "reopen"):
		return 0, 2, b""
	if fault in ("create", "allocate"):
		return 1, 2, b""
	if fault in ("first", "second"):
		return 1 if fault == "first" else 2, 2, None
	if fault in CLOSE_FAILURES:
		return 3, 3, b""
	require(fault in (None, "mirror", "release_copy", "read_info", "write_info"))
	return 3, 3, DATA


def attempt(pair, clusters, kind, old, ordinal=None, fault=None, baseline=None, retry=False):
	disk = prepare(pair, clusters, kind)
	m = pair.original
	if old:
		write_file(disk, PATH, OLD, True)
	# Exercise the explicit initialization in the header and the implicit
	# initialization at mount. Do not retain the preparation's FAT window.
	require(pair.call("volume_register", 1, VOLUME, results=1) == 0)
	interrupt(pair, start(PATH[3:], len(DATA)))
	media = [Fault(medium, ordinal) for medium in disk.media]
	loops, count = disk.call(foreground, media, BLOCKS, 2)
	a, b = [card.trace for card in media]
	require(a.calls == b.calls and a.snapshots == b.snapshots)
	errors = [i for i, t in enumerate(a.calls) if t[-1]]
	require(errors == ([] if ordinal is None else [ordinal]))
	if ordinal is not None:
		require(a.calls[:ordinal] == baseline[:ordinal] and a.calls[ordinal][:3] == baseline[ordinal][:3])
	expected, result, content = outcome(fault, old)
	require(count == expected and loops == count+1)
	require(m.read(RESULT) == result and m.read(FAILED, 1) == int(result == 2))
	require(m.read(BYTES) == (len(DATA) if result == 3 else 0))
	require(m.read(STATE, 1) == (14 if expected else 0))
	require(m.read(MODE) == 1 and m.read(PORT+24) == 115200 and not port_value(m, USART+20) & 0x40)
	require([e for e in m.events if e[0] in SCREENS] ==
		[("menu_clear",), ("dialog_screen", 5)]*(2 if expected else 1))
	locked = fault in CLOSE_FAILURES
	require(not m.read(FILE) and m.read(UPLOAD) == m.read(LOCKS) == (VOLUME if locked else 0))
	if retry:
		# Independent follow-up call. The poller itself ignores the close
		# status and leaves the write handle open on these four failures.
		require(locked and m.read(LOCKS+10, 2) == 0x100)
		before = len(disk.media[0].transfers)
		disk.call(close, UPLOAD)
		if fault == "commit":
			require(len(disk.media[0].transfers) == before and m.read(VOLUME+4, 1) == 1)
		else:
			require(len(disk.media[0].transfers) > before)
			content = DATA
	names = plan(disk, old, a.calls) if ordinal is None else None
	reread(disk, PATH, content)
	return names, a.calls


def verify(pair):
	with pair.intercept(*UI):
		for clusters, kind, old in product((1000, 5000, 90000), (0, 2), (False, True)):
			names, baseline = attempt(pair, clusters, kind, old)
			for index, name in enumerate(names):
				attempt(pair, clusters, kind, old, index, name, baseline)
				if name in CLOSE_FAILURES:
					attempt(pair, clusters, kind, old, index, name, baseline, True)
