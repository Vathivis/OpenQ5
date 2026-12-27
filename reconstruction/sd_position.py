"""Verify the packed print record, signed conversions and the exact target stores."""
from itertools import product
from random import Random
from struct import pack

from machine import require, SRAM, DATA
from sd_files import FILE

RECORD = 0x20009a28+0x44c
CONFIG = 0x2000a448
HEATERS = 0x20001724
BED = 0x200016cc
FIRST, SECOND = 0x20003700, 0x20003800
CURRENT, AXES = 0x20001ff0, 0x200020ec
OFFSET, ACTIVE, MOUNTED = 0x460, 0x46c, 0x46d


def record(pair, marker, offset, *, path=b"1:/Q5.CFG", bed=61, targets=(202, 157), output=144,
		rate=75, words=(1, 2, 3, 4, 5, 6, 7), tools=2, heated=1, second=SECOND):
	require(len(path) <= 32)
	pair.write(HEATERS, pack("<II", FIRST, second))
	pair.write(CONFIG+0x74, bytes((tools, heated)))
	pair.write(RECORD, pack("<B7IhBhhI32sB", marker, *words, rate, bed, *targets, offset, path, output))


def floating(value):
	return int.from_bytes(pack("<f", value), "little")


def check(pair, rng, marker, tools, heated, job, second, values):
	rate, bed, first, other, offset, output = values
	words = [rng.getrandbits(32) for _ in range(7)]
	record(pair, marker, offset, rate=rate, bed=bed, targets=(first, other), output=output,
		words=words, tools=tools, heated=heated, second=second)
	targets = []
	if marker != 0xa8:
		targets.extend((CURRENT+4*i, 4, word) for i, word in enumerate(words[:3]))
	targets.extend((AXES+4*i, 4, word) for i, word in enumerate(words[3:]))
	targets.append((AXES+16, 4, floating(rate)))
	if heated == 1:
		targets.append((BED+12, 4, floating(bed)))
	targets.extend(((FIRST+12, 4, floating(first)), (0x2000a26c, 4, floating(first))))
	if tools == 2:
		targets.append((second+12, 4, floating(other)))
		targets.append((0x2000a270, 4, floating(other if second == FIRST else first)))
	targets.extend(((0x2000202a, 1, output), (0x2000a29d, 1, output), (job+OFFSET, 4, offset)))
	pair.call("resume_position", job)
	require(pair.original.events == [("write", *target) for target in targets])


def verify(pair):
	rng = Random(0x96b8)
	pair.reset(rng.randbytes(65536))
	hooks = [(m, m.trace_writes(SRAM, DATA)) for m in pair.machines]
	try:
		for args in product((0, 0xa7, 0xa8, 0xa9, 255), (0, 1, 2, 3, 255), (0, 1, 2, 255),
				(FILE, 0x20004600), (SECOND, FIRST), (
					(-32768, 0, 32767, -32768, 0xffffffff, 0),
					(32767, 255, -1, 1, 0, 255), (123, 75, 201, 188, 512, 97))):
			check(pair, rng, *args)
		for marker in range(256):
			values = (rng.randrange(-32768, 32768), marker, rng.randrange(-32768, 32768),
				rng.randrange(-32768, 32768), rng.getrandbits(32), 255-marker)
			check(pair, rng, marker, 2, 1, FILE, SECOND, values)
	finally:
		for m, hook in hooks:
			m.cpu.hook_del(hook)
