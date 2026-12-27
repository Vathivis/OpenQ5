"""Check sign selection, NaN propagation, cancellation and rounding."""
from itertools import product
from random import Random


def vectors():
	base = (0, 1, 2, 0x123456, 0x400000, 0x7ffffe, 0x7fffff, 0x800000, 0x800001, 0xffffff,
		0x1000000, 0x1000001, 0x3000000, 0xb800000, 0xc000000, 0x33800000, 0x3f800000, 0x3f800001,
		0x3fffffff, 0x7f7fffff, 0x7f800000, 0x7f800001, 0x7fc00000, 0x7fc00001, 0x7fffffff)
	words = [sign | word for sign, word in product((0, 1 << 31), base)]
	yield from product(words, repeat=2)
	rng = Random(0x1abc8)
	for exp, left, right in product(range(1, 27), (0, 1 << 31), (0, 1 << 31)):
		for fraction in (0, 1, rng.getrandbits(23)):
			yield left | (exp << 23) | fraction, right | rng.getrandbits(23)
	for gap in (0, 1, 2, 8, 22, 23, 24, 25, 26):
		for _ in range(40):
			exp = rng.randint(gap, 254)
			a = rng.getrandbits(23) | (exp << 23) | (rng.getrandbits(1) << 31)
			b = rng.getrandbits(23) | ((exp-gap) << 23) | (rng.getrandbits(1) << 31)
			yield a, b
	for _ in range(320):
		yield rng.getrandbits(32), rng.getrandbits(32)


def verify(pair):
	pair.reset()
	for name in ("float_add", "float_subtract"):
		for a, b in vectors():
			pair.call(name, a, b, results=1)


def verify_extended(pair):
	"""Check every finite exponent pair, extra cancellation and midpoint cases."""
	pair.reset()
	rng = Random(0x22efc)
	for name in ("float_add", "float_subtract"):
		for ea, eb in product(range(255), repeat=2):
			x = (rng.getrandbits(1) << 31) | (ea << 23) | rng.getrandbits(23)
			y = (rng.getrandbits(1) << 31) | (eb << 23) | rng.getrandbits(23)
			pair.call(name, x, y, results=1)
		for gap, sign, i in product(range(28), (0, 0x80000000), range(128)):
			exp = rng.randint(gap, 254)
			fraction = (0, 1, 0x7fffff, rng.getrandbits(23))[i % 4]
			x = sign | (exp << 23) | fraction
			y = ((exp-gap) << 23) | rng.getrandbits(23)
			pair.call(name, x, y, results=1)
			pair.call(name, x, 0x80000000 | y, results=1)
