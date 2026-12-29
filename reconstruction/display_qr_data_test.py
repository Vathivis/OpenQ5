"""Check QR segment selection and payload bits with synthetic mixed text."""
from itertools import product
from random import Random

from display_qr_grid_test import GRID
from machine import require

SOURCE = 0x20005000
BITS, PAYLOAD, SEGMENTS = GRID+0x2d4, GRID+0x2d8, GRID+0x468


def encode(pair, text, group):
	pair.write(SOURCE, text+b"\0")
	try:
		result = pair.call("qr_payload", SOURCE, len(text), group, results=1, limit=2000000)
	except AssertionError as error:
		raise AssertionError(group, text) from error
	bits = pair.original.read(BITS)
	require(result == (bits != 0xffffffff))
	require(1 <= pair.original.read(SEGMENTS) <= len(text))
	return bits


def short(pair):
	for text, bits, first in ((b"1", 18, 0x10), (b"99", 21, 0x10), (b"123", 24, 0x10),
			(b"Q5", 24, 0x20), (b"QR.", 30, 0x20), (b"a", 20, 0x40), (b"\x81@", 25, 0x80)):
		require(encode(pair, text, 0) == bits)
		require(pair.original.read(PAYLOAD, 1) == first)
	for group in range(3):
		for char in range(256):
			encode(pair, bytes([char]), group)
		for a, b in product((0x80, 0x81, 0x9e, 0x9f, 0xa0, 0xdf, 0xe0, 0xea, 0xeb, 0xec),
				(0, 0x3f, 0x40, 0x7f, 0x80, 0xbf, 0xc0, 0xfc, 0xfd, 0xff)):
			encode(pair, bytes([a, b]), group)
		for length in (1, 2, 3, 5, 6, 8, 11, 12, 16, 20, 254, 255, 256, 257, 399, 400):
			for char in (b"1", b"A", b"_"):
				bits = encode(pair, char*length, group)
				if length == 256:
					require(bits <= 20)
		for length in (1, 2, 5, 19, 127, 128, 129, 199):
			encode(pair, b"\xe0\xa1"*length, group)


def mixed(pair, rng):
	for group, left, right, digits, alpha, reverse in product(range(3), (b"", b"aa"), (b"", b"ccc"),
			(1, 3, 5, 6, 7, 9, 12, 15), (1, 2, 4, 5, 9, 16), (0, 1)):
		a, b = b"9"*digits, b"Z"*alpha
		encode(pair, left+(b+a if reverse else a+b)+right, group)
	for group in range(3):
		for char in b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:":
			for sample in (bytes([char])+b"X", b"Z"+bytes([char]), b"Q5"+bytes([char])):
				encode(pair, sample, group)
		for length in (108, 142, 197, 200, 201, 202, 211, 227, 255):
			encode(pair, b"z"*length+b"0123456789"*2+b"!"*152, group)
		for i in range(450):
			if i % 3 == 0:
				text = rng.randbytes(rng.randrange(1, 80))
			else:
				items = (b"A", b"0", b"b", b" ", b"\x81@", b"\xeb\xbf", b":", b"\x9f\xfd")
				text = b"".join(rng.choice(items)*rng.randrange(1, 17) for _ in range(rng.randrange(1, 16)))
			encode(pair, text, group)


def capacity(pair):
	from display_qr_writes_linked import observe

	# A long byte segment on each side of a numeric segment stays split.
	# Move the last header and the last partial group across bit 3200.
	for group, digits in product(range(3), range(17, 24)):
		header = 12 if not group else 20
		fixed = 2*header+14+2*group+(digits*10+2)//3
		size = (3200-fixed)//8
		for delta in (-4, -2, -1, 0, 1):
			count = size+delta
			base = b"a"*192+b"7"*digits+b"!"*(count-192)
			if not delta:
				require(encode(pair, base, group) == fixed+count*8)
			for tail in (b"3"*20, b"M"*21):
				# Identical final RAM can hide missing -1 stores in the last
				# segment. Compare each address, width and value in order.
				with observe(pair.original) as stock, observe(pair.rewrite) as edited:
					require(encode(pair, base+tail, group) == 0xffffffff)
				require(stock == edited, "QR overflow stores", group, digits, delta, tail[:1])


def verify(pair):
	rng = Random(0x5ab10)
	pair.reset(rng.randbytes(65536))
	short(pair)
	mixed(pair, rng)
	capacity(pair)
