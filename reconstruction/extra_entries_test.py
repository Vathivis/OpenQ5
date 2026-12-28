"""Exercise two entries found outside the original control-flow walk."""
from itertools import product
from random import Random

from machine import require
import reports
from sd_spi_setup import transactions
from transfer import DATA, STATUS


def messages(pair):
	# A missing string suppresses one packet. An empty string sends a
	# zero-length packet. Neither changes how the next field is routed.
	values = (None, b"", b"Z:", b"test\x00tail", bytes(range(1, 256)))
	for buffered, left, right, shift in product((False, True), values, values, range(4)):
		if not buffered and None in (left, right):
			continue
		pair.reset()
		reports.configure(pair, buffered)
		pointers, texts = [], []
		for value, address in ((left, reports.LABEL+shift), (right, reports.LABEL+515-shift)):
			if value is not None:
				pair.write(address, value+b"\x00")
				pointers.append(address)
				texts.append(value.split(b"\x00")[0])
			else:
				pointers.append(0)
		pair.call("output_pair", *pointers, limit=500000)
		ending = b"\n" if buffered else b"\r\n"
		require(reports.output(pair.original) == b"".join(texts)+ending)
		if buffered:
			require(pair.original.events == [("packet", t) for t in (*texts, ending)])


def erase_request(pair):
	# Inspect the simulated peripheral bus. Require the exact three frames
	# and keep reading status until bit zero clears, regardless of high bits.
	rng = Random(0x23ca4)
	addresses = (0, 1, 0xff, 0x100, 0xfff, 0x1000, 0xffffff, 0x1000000, 0xffffffff,
		*(rng.getrandbits(32) for _ in range(23)))
	for address, busy, delay in product(addresses, (0, 1, 3, 17), (0, 1, 5)):
		pair.reset()
		replies = [rng.getrandbits(16) for _ in range(6)]
		replies += [rng.getrandbits(16) | 1 for _ in range(busy)]
		replies.append(0xfffe)
		pair.feed(DATA, replies)
		pair.feed(STATUS, ([1]*delay+[2]+[2]*delay+[1])*len(replies))
		pair.call("spi_erase_request", address)
		frames = transactions(pair.original)
		require(frames == [b"\x06", b"\x20"+address.to_bytes(4, "big")[1:], b"\x05"+b"\xa5"*(1+busy)])


def verify(pair):
	with pair.intercept("buffer_write"):
		messages(pair)
	erase_request(pair)
