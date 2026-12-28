"""Check the signed result of the two runtime helpers used by touch polling."""
from itertools import product
from random import Random

from machine import require

A, B = 0x20005500, 0x20005a00


def verify(pair):
	pair.reset()
	rng = Random(0x5ffc4)
	for value in (-2147483648, -2147483647, -65535, -51, -50, -1, 0, 1, 50, 51, 65535, 2147483647,
			*(rng.randint(-2147483648, 2147483647) for _ in range(512))):
		require(pair.call("abs_int", value, results=1) == abs(value))
	require(pair.call("compare_bytes", 0, 0, 0, results=1) == 0)
	for a, b, size in product(range(4), range(4), (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 16, 21, 33)):
		head = min(size, (-a) & 3)
		end = size - (size-head)%4
		for i in range(size+1):
			left = bytearray(rng.randbytes(size+1))
			left[i] = 252 if (i+b) & 1 else 0
			right = left[:i]+bytes([255-left[i]])+rng.randbytes(size-i)
			pair.write(A+a, bytes(left))
			pair.write(B+b, bytes(right))
			diff = left[i]-right[i] if i < size else 0
			if head <= i < end:
				diff = 1 if diff > 0 else -1
			require(pair.call("compare_bytes", A+a, B+b, size, results=1) == (diff & 0xffffffff))
	for size in (1, 3, 4, 12, 16, 31, 255, 512):
		pair.write(A, rng.randbytes(size))
		require(pair.call("compare_bytes", A, A, size, results=1) == 0)
