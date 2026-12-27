# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Rebuild, compare ARM behavior, and count instructions. No printer connection."""
from pathlib import Path
import math
import platform
import random
import statistics
import struct
import subprocess
import sys

import unicorn as un
from unicorn import arm_const as reg
from mesh_build import base, build, sha, source, stock, zig
import mesh_test as q
from mesh_test import Machine, ZERO, pack, bits, check, S, E
from optimize import GRID9, GRID9_F4, OUT, TARGETS, optimize

DEV = (*source[0][:3], 'build/F103-dev')
XY = [(x*80, y*80) for y in range(76, -77, -19) for x in range(-76, 77, 19)
	if math.hypot(x, y) <= 95]
ROD = round(214.1*80)**2
RADIUS = 106.9*80
TOWERS = [round(RADIUS*fn(math.radians(a))) for a in (210, 330, 90)
	for fn in (math.cos, math.sin)]

def native_math():
	# Use the bundled compiler without installing a Windows SDK or C runtime.
	if sys.platform == 'win32' and platform.machine().lower() in ('amd64', 'x86_64'):
		zig('clang', '--target=x86_64-pc-windows-msvc', '-O2', '-fno-stack-protector',
			'-ffreestanding', '-DQ5_NO_CRT', '-c', 'test_math.c', '-o', 'build/test_math.o')
		zig('lld-link', '/entry:main', '/nodefaultlib', '/subsystem:console',
			'/out:build/test_math.exe', 'build/test_math.o')
		subprocess.run(['build/test_math.exe'], check=True)
	else:
		zig('cc', '-O2', 'test_math.c', '-o', 'build/test_math')
		subprocess.run(['build/test_math'], check=True)
	print('PASS native C, 16777216 normalized fractions and 46340 square boundaries')

def machine(version, raw, nv=ZERO):
	m = Machine(DEV if version == 'test' else source[0], nv)
	if version == 'stock':
		m.m.mem_write(base, raw)
	return m

def geometry(m, single, floor=0):
	m.m.mem_write(0x20002024, bytes([0x80 if single else 0]))
	m.m.mem_write(0x20002050, pack('3I', *([bits(ROD) if single else ROD]*3)))
	m.m.mem_write(0x20002064, pack('7i', floor, *TOWERS))

def tower(m, x, y, z, lookup=False):
	# This is the entire callable three-tower conversion. Set the cache
	# counter to 14 to force an update, or reuse a zero correction.
	p = 0x20000100
	m.m.mem_write(p, pack('3i', x, y, z) + b'\xcc'*16)
	m.m.mem_write(0x20002878, pack('iii', 14 if lookup else 0, z, 0))
	status = m.call(0x1e580+0x7c, p, p+16)
	return status, struct.unpack('<iii', m.m.mem_read(p+16, 12))

def inline_towers(m, x, y, z, copy):
	# Recreate locals at the two inlined copies, stop before queue writes.
	cpu = m.m
	if copy == 1:
		start, stop, xy, zreg = 0x1bcd8, 0x1c150, 0x18, reg.UC_ARM_REG_R8
	else:
		start, stop, xy, zreg = 0x1fa4a, 0x1fed4, 0x10, reg.UC_ARM_REG_R9
	cpu.reg_write(reg.UC_ARM_REG_SP, S)
	cpu.mem_write(S+xy, pack('ii', y, x))
	cpu.reg_write(zreg, z)
	cpu.emu_start((base+start)|1, base+stop, count=10000)
	check(cpu.reg_read(reg.UC_ARM_REG_PC) == base+stop and cpu.reg_read(reg.UC_ARM_REG_SP) == S)
	read = cpu.reg_read
	if copy == 1:
		a, b = struct.unpack('<i', cpu.mem_read(S, 4))[0], read(reg.UC_ARM_REG_R11)
	else:
		a, b = read(reg.UC_ARM_REG_R10), read(reg.UC_ARM_REG_R9)
	return a, b, read(reg.UC_ARM_REG_R0)

def compare_motion(raw):
	rng = random.Random(217)
	machines = [machine(v, raw) for v in ('stock', 'grid', 'test')]
	poses = [(x, y, 16) for x, y in XY]
	while len(poses) < 512:
		x, y = rng.randint(-8000, 8000), rng.randint(-8000, 8000)
		if math.hypot(x, y) <= 7600:
			poses.append((x, y, rng.randrange(0, 16001)))
	for single in (True, False):
		for m in machines:
			geometry(m, single)
		for point in poses:
			ref = tower(machines[0], *point)
			check(ref[0] == 1, point)
			for m in machines:
				check(tower(m, *point) == ref, point, single, m.label)
				for copy in (1, 2):
					check(inline_towers(m, *point, copy) == ref[1], point, single, m.label, copy)
		for m in machines:
			geometry(m, single, floor=50000)
			check(tower(m, 0, 0, 16)[0] == 0, 'floor rejection')
	print('PASS 512 poses in both modes across three ARM paths, all images, floor rejection')
	a, _, b = machines
	for v in [0, 1, 0x7fffff, 0x800000, 0x7f7fffff, 0x7f800000, 0x80000000] + [
		rng.randrange(0x800000, 0x7f800000) for _ in range(2048)]:
		check(a.call(0x3811c+0x7c, v) == b.call('tower_sqrtf', v), hex(v))
	for n in (0, 1, 2, 3, 5, ROD-1, ROD, ROD+1, 2**31-1, 2**31, 2**32-1):
		for z in (-30000, -1, 0, 1, 20000, 2**30):
			args = struct.unpack('<4I', pack('dd', n, z))
			check(b.call('tower_height', *args) == int(math.sqrt(n)+z), n, z)
	print('PASS ARM square roots, signed Z and large-value fallback')

def progress_test(scenario, count):
	m = Machine(DEV)
	labels = []
	cpu = m.m
	def event(cpu, pc, size, name):
		check(cpu.reg_read(reg.UC_ARM_REG_R0) == 42)
		if name == 'is_window':
			cpu.reg_write(reg.UC_ARM_REG_R0, int(scenario != 'invalid'))
		else:
			location = cpu.reg_read(reg.UC_ARM_REG_R1)
			label = bytes(cpu.mem_read(location, 16)).split(b'\0')[0].decode('ascii')
			labels.append(label)
			if label.endswith('/77'):
				check(label == f'{len(m.probes):02}/77', 'count advanced without a reading')
		cpu.reg_write(reg.UC_ARM_REG_PC, cpu.reg_read(reg.UC_ARM_REG_LR))
	for name in ('is_window', 'set_label'):
		pc = base+TARGETS[name]
		cpu.hook_add(un.UC_HOOK_CODE, event, name, pc, pc)
	cpu.mem_write(0x2000288e, bytes([0 if scenario == 'away' else 29]))
	cpu.mem_write(0x2000a2ed, bytes([int(scenario != 'manual')]))
	cpu.mem_write(0x2000a419, bytes([int(scenario != 'hidden')]))
	cpu.mem_write(0x20002302, bytes([int(scenario != 'serial')]))
	cpu.mem_write(0x20002308, pack('h', 42))
	cpu.mem_write(0x2000ac3c, pack('I', base+0x6a0f4))
	if scenario in ('fail', 'bad', 'queue_error'):
		setattr(m, scenario, count+1)
	ok = m.survey()
	visible = scenario in ('normal', 'fail', 'bad', 'queue_error')
	expected = [f'{i:02}/77' for i in range(count+1)] + ['Autolevel'] if visible else []
	check(labels == expected, scenario, labels[-4:])
	check(ok == int(count == 77), scenario, ok)
	if ok:
		check(len(m.read()) == 81 and len(m.moves) == 77)
	else:
		check(not m.writes)

def compare_progress():
	for case in ('normal', 'manual', 'hidden', 'serial', 'away', 'invalid'):
		progress_test(case, 77)
	for case, count in [('fail', 0), ('bad', 37), ('queue_error', 76)]:
		progress_test(case, count)
	print('PASS button labels 00/77 through 77/77, restore, abort, hidden and inactive screens')

def benchmark(raw):
	# A constant +4 step surface isolates the difference in lookup cost.
	# Non-flat maps and interpolation are tested separately in mesh_test.py.
	initial = bytearray(ZERO)
	initial[0x546:0x5aa] = pack('25i', *([4]*25))
	init = Machine(source[0], initial)
	init.surface = lambda x, y: 4
	check(init.survey() == 1 and set(init.read().values()) == {4})
	all_results = {}
	for version in ('stock', 'grid', 'test'):
		m = machine(version, raw, initial if version == 'stock' else init.nv)
		counter = 0
		def count(cpu, pc, width, user_data):
			nonlocal counter
			counter += 1
		m.m.hook_add(un.UC_HOOK_CODE, count)
		m.m.ctl_flush_tb()
		def measure(name, operation, expected):
			nonlocal counter
			samples = []
			for x, y in XY:
				counter = 0
				value = operation(x, y)
				samples.append(counter)
				check(value == expected(x, y), name, x, y, value)
			all_results.setdefault(name, []).append((min(samples), statistics.median(samples), max(samples)))
		measure('Lookup at 0.2 mm', lambda x,y: m.z(x,y,16), lambda x,y: 4)
		measure('Lookup at 11 mm', lambda x,y: m.z(x,y,880), lambda x,y: 0)
		for single, mode in [(False, 'Double'), (True, 'Single')]:
			geometry(m, single)
			ref = machine('stock', raw, initial)
			geometry(ref, single)
			measure(mode+' / cached', lambda x,y: tower(m,x,y,16), lambda x,y: tower(ref,x,y,16))
			measure(mode+' / lookup', lambda x,y: tower(m,x,y,16,True), lambda x,y: tower(ref,x,y,20))
	lines = [
		'# F103 instruction counts', '',
		'The table gives the median number of ARM instruction callbacks per call. Parentheses show the minimum and maximum across 77 XY targets.',
		'Negative percentages indicate fewer instructions than 2.6. These counts do not measure clock cycles or print time.', '',
		'| Operation | 2.5 | 2.6 | 2.7 TEST9 | Change from 2.6 |',
		'| --- | ---: | ---: | ---: | ---: |',
	]
	for name, row in all_results.items():
		values = [f'{mid} ({lo}–{hi})' for lo, mid, hi in row]
		change = row[2][1]/row[1][1]-1
		lines.append('| ' + ' | '.join([name, *values, f'{change:+.1%}']) + ' |')
	lines.extend(['', '## Method', '',
		'The test runs the original Thumb code in Unicorn 2.1.4 with the Cortex-M3 model. It counts UC_HOOK_CODE events after clearing the translation cache. It resets the counter before each call. Test setup and output comparisons are outside the measured interval.', '',
		'The lookup rows call the correction routine at file offset 0x1a534. The tower rows call the complete three-tower conversion at 0x1e580. Both modes use the same synthetic geometry, 80 steps/mm, a 214.1 mm rod, a 106.9 mm radius and towers at 210°, 330° and 90°. The first layer is at 16 steps. The cache is preset to reuse zero or to force a fresh lookup. All grids have a uniform +4 step correction. Version 2.5 uses 5×5 and both later versions use 9×9. A separate test checks nonuniform maps.', '',
		'These are isolated calls. The actual mix depends on the mode, Z changes and cache reuse. The test excludes the planner, interrupts, display drawing, motors and physical probing. It cannot establish a higher maximum print speed.', '',
		'## Image SHA-256', '',
		f'- 2.5    `{sha(raw)}`',
		f'- 2.6    `{GRID9}`',
		f"- 2.7 TEST9    `{sha((OUT/'F103-dev.candidate').read_bytes())}`", '',
	])
	report = '\n'.join(lines)
	(OUT/'benchmark.md').write_text(report, encoding='utf-8')
	print(report.split('## Method')[0])

def main(directory):
	for target, expected in zip(source, (GRID9, GRID9_F4)):
		build(directory, target)
		check(sha(Path(target[3]+'.candidate').read_bytes()) == expected, '2.6 reproduction failed')
		q.main(target, directory)
	optimize()
	q.main(DEV, directory)
	raw = stock(directory, source[0])
	native_math()
	compare_motion(raw)
	compare_progress()
	benchmark(raw)
	for options in ([], ['--flat']):
		subprocess.run([sys.executable, 'gcode_replay.py', str(directory), *options], check=True)

if __name__ == '__main__':
	main(Path(sys.argv[1]))
