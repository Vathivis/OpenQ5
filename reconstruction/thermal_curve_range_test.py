"""Cross-check live and retained temperature conversions without a table oracle."""
from math import isfinite
from struct import pack, unpack

from machine import require
from thermal_control_test import BED, FIRST
from thermal_sensor_test import CHANNELS, CURVES, FILTERED


def domain(kind):
	# A retained raw word is signed on the final conversion. Iterate
	# in order of the interpolation argument, including the wrap.
	return range(-32768, 32768) if kind == 13 else range(4092-32767, 4092+32769)


def compare(pair, kind, samples):
	pair.reset()
	m = pair.original
	slot = kind % 3
	address = BED if slot == 1 else FIRST
	header = bytes((0x12, kind, slot, 3))
	tail = bytes.fromhex("456789ab")
	pair.write(address, header)
	pair.write(address+12, tail)
	pair.write(FILTERED, pack("<3H", 514, 977, 2039))
	last = None
	low = high = 0
	for sample in samples:
		raw = (sample if kind == 13 else 4092-sample) & 65535
		pair.write(CHANNELS, 3, 1)
		pair.write(FILTERED+2*slot, sample & 65535, 2)
		pair.write(address+4, pack("<HHI", raw ^ 65535, 0x9d87, 0x7fc00001))
		pair.call("read_temperature", address)
		observed = bytes(m.cpu.mem_read(address, 16))
		require(observed[:8] == header+pack("<HH", raw, 0x9d87) and observed[12:] == tail, kind, sample)
		temp = unpack("<f", observed[8:12])[0]
		require(isfinite(temp), kind, sample, temp)
		if last is not None:
			require(temp >= last if kind == 13 else temp <= last, kind, sample, last, temp)
		last = temp
		if 0 <= sample < 4096:
			low += temp < -10
			high += temp > 260

		# Supply a different ADC value and a stale temperature. With
		# acquisition disabled, only the retained raw word should matter.
		pair.write(CHANNELS, 0, 1)
		pair.write(FILTERED+2*slot, (sample ^ 65535) & 65535, 2)
		pair.write(address+8, 0x7fc00002)
		pair.call("read_temperature", address)
		require(m.cpu.mem_read(address, 16) == observed, kind, sample, raw)
		require(not m.events)
	return low, high


def verify(pair):
	for kind in CURVES:
		r = domain(kind)
		values = {r.start, r.start+1, r.stop-1, r.stop-2, -1, 0, 1, 2, 3, 4, 5,
			4091, 4092, 4093, 4094, 4095, 4096, 32766, 32767, *range(0, 4096, 97)}
		if kind != 13:
			values.update((32768, 32769))
		compare(pair, kind, sorted(values))


def verify_extended(pair):
	for kind in CURVES:
		low, high = compare(pair, kind, domain(kind))
		print("PASS curve", kind, "65536 live and 65536 retained. For 12-bit inputs",
			low, "below -10 and", high, "above 260", flush=True)
