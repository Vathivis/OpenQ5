"""Conditional test of the inherited key at 0x8004. No inference of the prologue."""
from itertools import product

from machine import FLASH, SRAM, require
import sd_config_tail as tail

KEY = b">cfg_wifi_cloud_host:"
PORT = b">cfg_cloud_port:"
TEST_KEY = SRAM+0x8000
# Sequence of full address words in the mapped part of the reader.
# The contiguous names are independently checked in the stock literal data.
WORDS = (
	0x8000, 0x808c, 0x8138, 0x813c, 0x8278,
	0x827c, 0x83b8, 0x83bc, 0x84f8, 0x84fc,
	0x8644, 0x8648, 0x879c, 0x87a0, 0x88f4, 0x88f8,
	0x8a44, 0x8a48, 0x8a4c, 0x8c1c, 0x8c20, 0x8c24, 0x8c2c,
	0x8c30, 0x8c38, 0x8c3c, 0x8c40, 0x8c44, 0x8c48, 0x8c4c, 0x8c50,
	0x8c54, 0x8c58, 0x8c5c, 0x956c, 0x9570, 0x969c, 0x96a0, 0x96a4,
	0x96a8, 0x96ac, 0x96b0, 0x96b4,
)


def pool(m):
	location = FLASH+0x6e05c
	candidates = []
	for word in WORDS:
		require(m.read(FLASH+word) == location, hex(word))
		key = m.string(location)
		require(key.startswith(b">"))
		if key.endswith(b":") and len(key) == 21:
			candidates.append(word)
		location = (location+len(key)+4) & ~3
	require(candidates == [0x8c2c])
	require(m.read(FLASH+0x8c28) == tail.CHANGED)
	for word, at, name in ((0x8c2c, 0x6e20c, KEY), (0x8c30, 0x6e224, PORT)):
		require(m.read(FLASH+word) == FLASH+at and m.string(FLASH+at) == name)


def sample(view, text, used, expected, port=None):
	m = view.original
	matched = expected is not None
	view.write(tail.ADDRESS-1, b"?"*102)
	view.write(tail.CHANGED, 0x87654321)
	view.write(tail.VALUE, b"!"*201)
	view.write(tail.LINE, text.ljust(1024, b"\0"))
	view.call("config_address_tail", tail.FILE, tail.LINE, TEST_KEY, used)
	# At the private stop the stack still contains the original counter.
	remaining = 0 if matched else used
	require(m.read(tail.FRAME, 2) == remaining)
	host = b"?"*96
	if matched:
		host = bytes(96) if used else expected[:96].ljust(96, b"\0")
	require(m.cpu.mem_read(tail.ADDRESS-1, 102) == b"?"+host+b"?"*5, text[:40])
	require(m.read(tail.CHANGED) == (1 if matched else 0x87654321) and not m.events)
	if port is not None:
		# Supply the outgoing counter at the independent next entry.
		require(not tail.apply(view, text, remaining))
		want = 0 if remaining else port
		require(m.cpu.mem_read(tail.ADDRESS, 96) == host and m.read(tail.ADDRESS+96) == want)
		require(m.read(tail.CHANGED) == 1)


def verify(pair):
	pair.reset()
	pool(pair.original)
	with tail.fragments(pair) as view:
		# Both machines receive an explicit key in RAM. The C machine
		# has no original flash mapping and never reads the literal pool.
		view.write(TEST_KEY, KEY+b"\0")
		for length, ending, used in product((0, 1, 2, 20, 21, 94, 95, 96, 97, 200),
				(b"#end", b"\r", b"\n"), (0, 1, 2, 95)):
			host = (b"example.invalid."*14)[:length]
			sample(view, KEY+b" \t"+host+ending, used, host)
		for used in (0, 1, 95):
			sample(view, b"# "+KEY+b"A b\tc#"+KEY+b"second\n", used, b"Abc")
			sample(view, b"\t"+KEY+b"a\vb\fc\n", used, b"a\vb\fc")
			sample(view, KEY.swapcase()+b"x\r\n", used, None)
			sample(view, KEY[:-1]+b" 1\n", used, None)
			for port in (0, 10086, 99999, 100000, 4294967295):
				text = PORT+str(port).encode()+b"\n"
				sample(view, text, used, None, port)
				sample(view, KEY+b"example.invalid #"+text, used, b"example.invalid", port)
				sample(view, text.rstrip()+b"#"+KEY+b"a\n", used, b"a", port)
		require(view.counts == {"q5_config_address_tail": 177, "q5_config_line_tail": 45})
		print("Conditional fragment comparisons", view.counts.total(), flush=True)
