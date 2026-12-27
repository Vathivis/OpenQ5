"""Check GUI handles, first fit, compaction, unchanged strings and failed replacement."""
from random import Random

from machine import require

POOL, MEMORY, SLOT, TEXT = 0x200068b8, 0x20006d5c, 0x20003000, 0x20003200


def allocate(pair, count, name="gui_allocate"):
	return pair.call(name, count, results=1)


def obj(pair, h):
	return pair.original.read(POOL+20+6*h, 2)+MEMORY


def pool(pair):
	rng = Random(0x58d14)
	for size in (0, 1, 3, 4, 5, 37, 112, 6140, 6141, 6144, 6145):
		for name in ("gui_reserve", "gui_allocate", "gui_calloc"):
			pair.reset()
			pair.write(MEMORY, rng.randbytes(6144))
			h = allocate(pair, size, name)
			if size > 6140:
				require(h == 0)
			if h and name == "gui_calloc":
				require(pair.original.read(obj(pair, h), size) == 0)
			pair.call("gui_free", h)
			pair.call("gui_free", h)
	pair.reset()
	for i in range(193):
		require(allocate(pair, 4) == i+1)
	require(allocate(pair, 4) == 0)
	for h in (193, 1, 88, 117):
		pair.write(SLOT, h, 2)
		pair.call("gui_release", SLOT)
		require(pair.original.read(SLOT, 2) == 0)
	for h in (1, 88, 117, 193):
		require(allocate(pair, 4) == h)
	# Neither hole is large enough. Two blocks must move toward the start.
	pair.reset()
	for i, size in enumerate((700, 1900, 700, 2000), start=1):
		h = allocate(pair, size)
		pair.write(obj(pair, h), bytes([i])*size)
	for h in (1, 3):
		pair.call("gui_free", h)
	require(allocate(pair, 2100) == 1)
	require(obj(pair, 2) == MEMORY+4 and obj(pair, 4) == MEMORY+1904)
	for h, size in ((2, 1900), (4, 2000)):
		require(pair.original.cpu.mem_read(obj(pair, h), size) == bytes([h])*size)
	pair.reset()
	active = set()
	for _ in range(700):
		if active and rng.random() < 0.41:
			h = rng.choice(sorted(active))
			active.remove(h)
			pair.call("gui_free", h)
		else:
			size = rng.randrange(1, 600)
			h = allocate(pair, size, rng.choice(("gui_reserve", "gui_allocate", "gui_calloc")))
			if h:
				require(h not in active)
				active.add(h)
				pair.write(obj(pair, h), rng.randbytes(size))
		require(pair.original.read(POOL) == len(active))


def text_and_images(pair):
	pair.reset()
	for s in (None, b"", b"X", b"X", b"Xy", b"X", b"\xe2\x80\xa2", b"old value", b"", None):
		source = TEXT if s is not None else 0
		pair.write(TEXT, (s or b"")+bytes(4))
		length = pair.call("gui_text_length", source, results=1)
		require(length == (len(s) if source else 0xffffffff))
		old = pair.original.read(SLOT, 2)
		changed = pair.call("gui_text_changed", old, source, results=1)
		updated = pair.call("copy_label", SLOT, source, results=1)
		require(updated == bool(changed and source))
		if updated:
			h = pair.original.read(SLOT, 2)
			require(pair.original.string(obj(pair, h)) == s)
	for x, y in ((-1, 1), (300, 240), (0x12345, -65539)):
		h = pair.call("gui_bitmap", TEXT, x, y, results=1)
		require(pair.original.read(obj(pair, h)+4) == TEXT)
	pair.reset()
	pair.write(TEXT, b"abc\0")
	require(pair.call("copy_label", SLOT, TEXT, results=1) == 1)
	require(allocate(pair, 6136) == 2)
	pair.write(TEXT, b"def\0")
	require(pair.call("copy_label", SLOT, TEXT, results=1) == 0)
	require(pair.original.string(obj(pair, 1)) == b"abc")
	require(pair.call("gui_bitmap", TEXT, 5, 3, results=1) == 0)


def verify(pair):
	pool(pair)
	text_and_images(pair)
