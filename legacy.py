# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4"]
# ///
"""Independent model of the stock F103 5×5 correction and a stock ARM comparison."""
from ctypes import c_float
from pathlib import Path
import random
import sys

PITCH = (3400, 3400)
ORIGIN = (-6800, -6800)
FADE = (80, 800)

def interpolate(a, b, offset, pitch):
	# SDIV truncates toward zero. Python // rounds negative quotients down.
	product = (b-a)*offset
	step = abs(product)//pitch
	return a-step if product < 0 else a+step

def correction(values, x, y, z=0, *, enabled=True, suppressed=False,
		pitch=PITCH, origin=ORIGIN, fade=FADE):
	"""Return signed steps. Input coordinates, table values and limits are in steps."""
	start, end = fade
	if not enabled or suppressed or z > end:
		return 0
	dx, dy = pitch
	x -= origin[0]
	y -= origin[1]
	# Only cell indices saturate. Distances outside a boundary extrapolate.
	i = min(3, max(0, x//dx))
	j = min(3, max(0, y//dy))
	index = i+5*j
	low = interpolate(values[index], values[index+1], x-i*dx, dx)
	high = interpolate(values[index+5], values[index+6], x-i*dx, dx)
	height = interpolate(low, high, y-j*dy, dy)
	if z <= start or z < 1:
		return height
	# The original uses single-precision multiplication followed by division.
	scaled = c_float(c_float(height).value*c_float(end-z).value).value
	return int(c_float(scaled/c_float(end-start).value).value)

def test_legacy(directory):
	import unicorn as un
	from unicorn import arm_const as reg
	from mesh_build import base, source, stock
	from mesh_test import END, S, check, pack

	raw = stock(directory, source[0])
	D, E = 0x20001f18, 0x20009a28
	cpu = un.Uc(un.UC_ARCH_ARM, un.UC_MODE_THUMB | un.UC_MODE_MCLASS)
	cpu.ctl_set_cpu_model(reg.UC_CPU_ARM_CORTEX_M3)
	size = (len(raw)+4095) & ~4095
	cpu.mem_map(base, size)
	cpu.mem_write(base, raw)
	cpu.mem_protect(base, size, un.UC_PROT_READ | un.UC_PROT_EXEC)
	cpu.mem_map(0x20000000, 65536)
	cpu.mem_write(D+8, pack('ii', 3400, 6800))
	cpu.mem_write(D+0x20, pack('iiB', 80, 800, 1))
	cpu.mem_write(0x2000a44c, b'\x03')
	count = 0
	def compare(values, x, y, z, **options):
		nonlocal count
		cpu.reg_write(reg.UC_ARM_REG_SP, S)
		cpu.reg_write(reg.UC_ARM_REG_LR, END|1)
		for i, value in enumerate((D, x, y, z)):
			cpu.reg_write(reg.UC_ARM_REG_R0+i, value & 0xffffffff)
		cpu.emu_start((base+0x1a534)|1, END, count=5000)
		check(cpu.reg_read(reg.UC_ARM_REG_PC) == END and cpu.reg_read(reg.UC_ARM_REG_SP) == S)
		word = cpu.reg_read(reg.UC_ARM_REG_R0)
		actual = word if word < 2**31 else word-2**32
		expected = correction(values, x, y, z, **options)
		check(actual == expected, 'legacy lookup', x, y, z, options, actual, expected)
		count += 1
		return actual

	rng = random.Random(103)
	ramp = [17*i-11*j-20 for j in range(5) for i in range(5)]
	for values in (ramp, [-37]*25, [37]*25, [rng.randint(-160, 160) for _ in range(25)]):
		cpu.mem_write(E+0x546, pack('25i', *values))
		for j in range(5):
			for i in range(5):
				x, y = 3400*(i-2), 3400*(j-2)
				check(compare(values, x, y, 0) == values[i+5*j])
				for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
					compare(values, x+dx, y+dy, 0)
				if i < 4 and j < 4:
					for dx, dy in [(27, 128), (1700, 1700), (3127, 832), (3399, 3399)]:
						compare(values, x+dx, y+dy, 0)
		for edge in (-8000, -7600, -6801, 6801, 7600, 8000):
			for x, y in [(edge, 0), (0, edge), (edge, -edge)]:
				for z in (-1, 0, 1, 79, 80, 81, 440, 799, 800, 801):
					compare(values, x, y, z)
		for _ in range(500):
			compare(values, rng.randint(-8000, 8000), rng.randint(-8000, 8000), rng.randint(-100, 900))

	cpu.mem_write(E+0x546, pack('25i', *ramp))
	check(compare(ramp, 7600, 0, 0) == 30 and compare(ramp, 6800, 0, 0) == 26)
	cpu.mem_write(D+0x28, b'\0')
	check(compare(ramp, 7600, 0, 0, enabled=False) == 0)
	cpu.mem_write(D+0x28, b'\1')
	cpu.mem_write(D+0x10c, b'\x40')
	check(compare(ramp, 7600, 0, 0, suppressed=True) == 0)
	cpu.mem_write(D+0x10c, b'\0')
	# Exercise the other branch with deliberately unequal X and Y spacings.
	cpu.mem_write(0x2000a44c, b'\x02')
	cpu.mem_write(D+0x10, pack('4i', 3000, -5500, 2100, -4300))
	for _ in range(256):
		compare(ramp, rng.randint(-8000, 8000), rng.randint(-8000, 8000), rng.randint(0, 801),
			pitch=(3000, 2100), origin=(-5500, -4300))
	print('PASS', count, 'stock F103 5x5 lookups, nodes, interiors, extrapolation, gates and fade')

if __name__ == '__main__':
	test_legacy(Path(sys.argv[1]))
