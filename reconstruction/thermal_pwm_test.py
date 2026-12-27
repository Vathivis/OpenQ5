"""Check one PWM interrupt at a time and complete 64, 256 and 390 tick periods."""
from itertools import product
from random import Random
from struct import pack

from machine import require

CONFIG = 0x2000a448
DERIVED = 0x2000a5a4
DUTY = 0x2000ce08
PHASE = 0x2000cc48
LATCH = 0x2000cc50
START = 0x2000a22a
TICKS = 0x2000ce38
DUE = 0x2000ce86
SAMPLES = 0x2000ce30
SUM = 0x2000cc24
COUNT = 0x2000cc4c
FILTERED = 0x2000cd84
PORTS = ((0x40011010, 8), (0x40010810, 1), (0x40010c10, 2))


def tick(pair):
	pair.call("pwm_and_adc")
	return pair.original.events


def pulses(pair):
	pair.reset()
	pair.write(CONFIG + 0x74, bytes([1, 1]))
	pair.write(DERIVED + 0x31, 2, 1)
	for duty in range(256):
		pair.write(DUTY, bytes([duty])*3)
		pair.write(PHASE, bytes(2))
		on = [("write", port + (0 if duty else 4), 4, bit) for port, bit in PORTS]
		require(tick(pair) == (on if duty else [on[0], on[2], on[1]]))
		if duty:
			# New requests must not displace the latched byte mid-period.
			pair.write(DUTY, bytes([duty ^ 255])*3)
			pair.write(PHASE, bytes([duty])*2)
			off = [("write", port+4, 4, bit) for port, bit in PORTS]
			require(tick(pair) == ([] if duty == 255 else [off[0], off[2], off[1]]))
	for startup, n in product((0, 1, 2, 8, 255), (0, 388, 389, 390, 0xfffffffe, 0xffffffff)):
		pair.write(START, startup, 1)
		pair.write(PHASE, bytes([20, 200]))
		pair.write(LATCH + 2, 20, 1)
		pair.write(TICKS, n)
		pair.write(DUE, 0, 1)
		due = ((n+1) & 0xffffffff) >= 390
		require(tick(pair) == ([] if startup else [("write", 0x40010c14, 4, 2)]))
		require(pair.original.read(DUE, 1) == due)
		require(pair.original.read(START, 1) == max(0, startup - due))


def filters(pair, rng):
	pair.reset()
	for channels, bed, kind, n in product(range(8), (0, 1, 2), (100, 101),
			(0, 62, 63, 64, 0x7fffffff, 0x80000000, 0xffffffff)):
		pair.write(CONFIG + 0x74, bytes([2, bed]))
		pair.write(CONFIG + 5, kind, 1)
		pair.write(DERIVED + 0x14, channels, 1)
		pair.write(DERIVED + 0x31, 4, 1)
		pair.write(COUNT, n)
		pair.write(SAMPLES, rng.randbytes(6))
		pair.write(SUM, rng.randbytes(32))
		pair.write(FILTERED, rng.randbytes(16))
		pair.write(PHASE, bytes([rng.randrange(256), rng.randrange(256)]))
		pair.write(LATCH, rng.randbytes(6))
		pair.write(DUTY, rng.randbytes(6))
		tick(pair)


def sequence(pair):
	pair.reset()
	pair.write(CONFIG + 0x74, bytes([1, 1]))
	pair.write(DERIVED + 0x14, 2, 1)
	pair.write(DERIVED + 0x31, 3, 1)
	pair.write(DUTY, bytes([255, 29, 0, 120]))
	pair.write(START, 1, 1)
	acc = [0, 0]
	for step in range(780):
		raw = [(step*139 + 3) & 4095, 4095 - (step*17 & 4095)]
		pair.write(SAMPLES, pack("<3H", raw[0], 1234, raw[1]))
		if step == 49:
			pair.write(DUTY, bytes(4))
		events = tick(pair)
		if step in (256, 512):
			require(("write", 0x40011014, 4, 8) in events and ("write", 0x40010814, 4, 1) in events)
		for i in range(2):
			acc[i] += raw[i] >> 2
		if step % 64 == 63:
			for i in range(2):
				require(pair.original.read(FILTERED + 2*i, 2) == acc[i] >> 4)
			acc = [0, 0]
		require(pair.original.read(DUE, 1) == (step % 390 == 389))
		pair.write(DUE, 0, 1)


def verify(pair):
	pulses(pair)
	filters(pair, Random(0xf0cc))
	sequence(pair)
