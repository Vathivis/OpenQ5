"""Check resume scanning at the command receiver, queue, watchdog and file boundaries."""
from itertools import product
from random import Random

from unicorn.arm_const import UC_ARM_REG_PRIMASK
from machine import require
from sd_files import FILE, FLAGS, POSITION
from sd_media import Session, direct
from sd_open import opened, close
from sd_position import OFFSET, ACTIVE, AXES, floating
from sd_reads import BUF

HEAD, PENDING, LINE, SLOT = 0x20002440, 0x20002447, 0x2000244c, 0x200024bc
DEBUG, BUFFERED, WATCHDOG = 0x20002027, 0x2000a22b, 0x40003000
UNSET = 0x4cbebc20
GOOD = (floating(37.25), floating(-25.5), floating(2))
CHANNELS = ("receive_commands", "buffer_write", "serial_byte")


def output(pair):
	def buffered(m, channel, data, count, _):
		require(channel == 2 and count < 256)
		m.events.append(("text", bytes(m.cpu.mem_read(data, count))))

	def serial(m, port, value, *_):
		m.events.append(("text", bytes([value])))
		return 1

	pair.mock("buffer_write", buffered)
	pair.mock("serial_byte", serial)


def text(m):
	return b"".join(event[1] for event in m.events if event[0] == "text")


def receiver(pair, script, job=FILE):
	"""A row is the new file offset, three optional raw words or no command, and the active flag."""
	indices = {m: 0 for m in pair.machines}

	def receive(m, *_):
		i = indices[m]
		require(i < len(script) and m.cpu.reg_read(UC_ARM_REG_PRIMASK) == 1)
		require(m.read(job+ACTIVE, 1) == 1 and not m.read(PENDING, 1))
		current = SLOT+92*m.read(HEAD, 1)
		require(all(m.read(current+j) == UNSET for j in (12, 16, 24)))
		position, axes, active = script[i]
		m.events.append(("receive", i, m.read(job+OFFSET), current))
		m.write(job+OFFSET, position)
		m.write(job+ACTIVE, active, 1)
		if axes is not None:
			m.write(current, 8 | 16 | 64)
			for offset, value in zip((12, 16, 24), axes):
				if value is not None:
					m.write(current+offset, value)
			m.write(PENDING, 1, 1)
		indices[m] += 1

	pair.mock("receive_commands", receive)
	output(pair)
	return indices


def run(pair, script, restart, *, job=FILE, start=25, head=0, masked=0, echo=0, disk=None, fail=None):
	if disk is None:
		# Failed file validation is intentional. The original ignores the seek result.
		pair.reset()
		pair.write(job, 0)
	pair.write(job+OFFSET, start)
	pair.write(HEAD, bytes((head, 0x53, 0xa2)))
	pair.write(PENDING, 0, 1)
	pair.write(LINE, b"\x7c"*96)
	pair.write(SLOT, b"\xe5"*92)
	pair.write(AXES, b"\x9c"*16)
	pair.write(DEBUG, int(bool(echo)), 1)
	pair.write(BUFFERED, int(echo == 2), 1)
	seen = receiver(pair, script, job)

	def perform(pair):
		return pair.call("resume_print", job, results=1, masked=masked, limit=2000000)

	code = perform(pair) if disk is None else disk.call(perform, fail=fail)
	m = pair.original
	require(code == (0xffffffff if restart is None else 0))
	require(all(n == len(script) for n in seen.values()))
	require(m.cpu.reg_read(UC_ARM_REG_PRIMASK) == 0)
	require(not m.read(job+ACTIVE, 1))
	require(not m.read(PENDING, 1))
	require(m.events.count(("write", WATCHDOG, 4, 0xaaaa)) == len(script)-int(restart is not None))
	require(m.read(AXES+8) == 0x9c9c9c9c)
	if restart is None:
		require(m.read(job+OFFSET) == script[-1][0])
		require(m.cpu.mem_read(AXES, 16) == b"\x9c"*16)
		require(m.cpu.mem_read(LINE, 96) == b"\x7c"*96)
	else:
		x, y, e = script[-1][1]
		require(m.read(job+OFFSET) == restart)
		require((m.read(AXES), m.read(AXES+4), m.read(AXES+12)) == (x, y, e))
		require(m.read(HEAD, 3) == 0)
		require(not m.read(LINE, 96) and not m.read(SLOT, 92))
	if echo:
		ending = b"\n" if echo == 2 else b"\r\n"
		require(text(m) == b"Echo: X37.25 Y-25.50 E2.0000"+ending, text(m))


def queue(pair):
	for job, masked, head, start in product((FILE, 0x20004500), range(2), (0, 1, 3), (0, 25, 512, 0xffffffff)):
		for gap in (0, 1, 4):
			script = [(10+i, None, 1) for i in range(gap)]
			options = dict(job=job, masked=masked, head=head, start=start)
			run(pair, script+[(81, GOOD, 1)], start, **options)
			run(pair, script+[(84, None, 0)], None, **options)
			run(pair, script+[(87, (None, None, None), 0)], None, **options)
			run(pair, script+[(89, (None, 0, 0), 1), (102, None, 1), (114, GOOD, 0)], 89, **options)
			run(pair, script+[(91, (0, 0, None), 1), (95, (0, None, 0), 1), (108, GOOD, 1)], 95, **options)
	for echo in (1, 2):
		run(pair, [(52, GOOD, 1)], 25, echo=echo)


def thresholds(pair):
	for axis, word in product(range(3), (None, 0, 1, 0x80000000, 0x7f800000, 0xff800000, 0x7fc01234,
			0xffd00123, 0x7fffffff, 0xffffffff, 0x4f000000, 0xcf000000, *range(UNSET-12, UNSET+13))):
		axes = list(GOOD)
		axes[axis] = word
		accepted = word is not None and (word < UNSET or word >= 0x80000000)
		run(pair, [(91, axes, 0)], 25 if accepted else None)
	rng = Random(0x994c)
	for _ in range(256):
		axes = tuple(rng.getrandbits(32) for i in range(3))
		accepted = all(word < UNSET or word >= 0x80000000 for word in axes)
		run(pair, [(52, axes, 0)], 25 if accepted else None)


def seek_card(pair):
	for clusters, size in product((1000, 5000, 90000), (1, 2)):
		disk = Session(pair, 2, clusters, size, 2048)
		content = Random(clusters).randbytes(3011)
		require(disk.call(opened, mode=3) == 0)
		pair.write(BUF, content)
		require(disk.call(direct, "file_write", len(content)) == 0)
		disk.call(close)
		require(disk.call(opened) == 0)
		for target in (0, 1, 510, 511, 512, 513, 1705, 2048, 3011, 3543, 0xffffffff):
			script = [(target, (None, 0, 0), 1), (113, None, 1), (134, GOOD, 1)]
			run(pair, script, target, disk=disk)
			require(pair.original.read(POSITION) == min(target, len(content)))
			require(disk.call(direct, "file_read", 17) == 0)
			expected = content[target:target+17]
			require(pair.original.cpu.mem_read(BUF, len(expected)) == expected)
		disk.call(close)
		require(disk.call(opened) == 0)
		first = disk.data+size*(pair.original.read(FILE+16)-2)
		run(pair, [(71, GOOD, 1)], 25, disk=disk, fail=(False, first))
		require(disk.media[0].transfers[-1] == (False, first, 1, True))
		require(pair.original.read(FLAGS, 1) & 128)
		disk.call(close)


def verify(pair):
	with pair.intercept(*CHANNELS):
		queue(pair)
		thresholds(pair)
		seek_card(pair)
