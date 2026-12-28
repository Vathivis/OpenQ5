# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4"]
# ///
"""Drive the F103 ASCII parser, command dispatcher and delta queue in emulation."""
from pathlib import Path
import argparse
import json
import re
import struct
from itertools import zip_longest

import unicorn as un
from unicorn import arm_const as reg
from mesh_build import base, sha, source, stock
import mesh_test as q
from mesh_test import Machine, S, ZERO, check, pack
from optimize import GRID9, OUT
from verify import DEV, geometry, tower
from replay import points

PARSER = 0x26fd4
AFTER_COMMAND = 0x278fa
INPUT = 0x2000e000
FIXTURE = Path('fixtures/moves.gcode')
NUMBER = r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)'
SUPPORTED = re.compile(rf'(?:G[01](?: +[XYZEF]{NUMBER})+|G21|G9[01]|G92 +E0(?:\.0*)?|M8[23]|M204 +S\d+)')

def commands(path):
	for number, raw in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
		line = raw.partition(';')[0].strip()
		if not line:
			continue
		# Reject syntax outside the exercised subset before the firmware's
		# fixed-length input loop can truncate a command or split a line.
		keys = [arg[0] for arg in line.split()[1:]]
		if (not line.isascii() or len(line) > 78 or not SUPPORTED.fullmatch(line)
			or len(set(keys)) != len(keys)):
			raise ValueError(f'Unsupported command on line {number}: {line}')
		yield number, line

def maps(old, new, flat=False):
	if flat:
		legacy, dense = [4]*25, [4]*81
	elif old:
		_, legacy = points(old, 42.5, 2)
		_, dense = points(new, 19, 4)
	else:
		legacy = [x-2*y for y in range(-2,3) for x in range(-2,3)]
		dense = [x-2*y+(x*y)//3 for y in range(-4,5) for x in range(-4,5)]
	initial = bytearray(ZERO)
	initial[0x546:0x5aa] = pack('25i', *legacy)
	# Only map preparation uses the EEPROM mock. No probe or movement
	# mocks are installed in the command interpreter below.
	writer = Machine(source[0], initial)
	writer.m.mem_write(0x20000100, pack('81h', *dense))
	check(writer.call('storemap', 0x20000100) == 1)
	return bytes(initial), bytes(writer.nv)

class Interpreter:
	def __init__(self, version, raw, nv, single, enabled=True, *, image=None, program=None):
		image = image or (DEV if version == 'test' else source[0])
		self.m = Machine(image, nv, simulate_probe=False, original=raw if version == 'reference' else None, program=program)
		self.cpu = self.m.m
		if version == 'stock':
			self.cpu.mem_write(base, raw)
		self.name = version
		self.single = single
		self.segments = []
		self.visits = set()
		geometry(self.m, single)
		# Deterministic F103 RAM fixture. All addresses below are actual RAM,
		# not offsets in the image. Unspecified memory starts at zero.
		for addr, fmt, *values in [
			(0x20001f40, 'B', int(enabled)),        # correction switch
			(0x20001f50, 'f', 95), (0x20001f60, 'f', 1/95),  # E steps/mm
			(0x2000205c, 'f', 100**2),             # radial limit squared
			(0x200020bc, 'f', 200),                # Z range
			(0x200020c4, 'fi', 40, 100),           # feed and multiplier
			(0x20002030, 'hh', 70, 180),           # travel and print segments/s
			(0x20001fc4, '4f', 200, 200, 200, 50),
			(0x2000204c, 'i', 33000),              # upper tower limit
			(0x20001748, 'I', 0x2000df00),         # synthetic extruder
			(0x2000df20, 'f', 10), (0x2000df38, 'f', 210),
			(0x2000a4a8, 'f', 170), (0x20002040, 'f', 1),
			(0x200020d0, '2f', 10, 10),
		]:
			self.cpu.mem_write(addr, pack(fmt, *values))
		ok, self.previous = tower(self.m, 0, 0, 0)
		check(ok == 1)
		self.cpu.mem_write(0x20001fe0, pack('3i', *self.previous))
		for offset in (0x232c8, 0x14a30, 0x1eaa0, 0x1f960, 0x1f644, 0x114e2,
			0x107b0, 0x27924, 0x23232, 0x2335a, 0x1fa30, 0x1fbc2, 0x1fea4):
			pc = base + offset
			self.cpu.hook_add(un.UC_HOOK_CODE, self.observe, offset, pc, pc)

	def read(self, addr, fmt):
		return struct.unpack('<'+fmt, self.cpu.mem_read(addr, struct.calcsize('<'+fmt)))

	def observe(self, cpu, pc, size, offset):
		self.visits.add(offset)
		if offset == 0x232c8:
			# Serial output from G90/G91. Do not execute the UART driver.
			cpu.reg_write(reg.UC_ARM_REG_PC, cpu.reg_read(reg.UC_ARM_REG_LR))
		elif offset == 0x1f960:
			sp = cpu.reg_read(reg.UC_ARM_REG_SP)
			ptr = cpu.reg_read(reg.UC_ARM_REG_R11) + 12
			flags, *steps = self.read(ptr, 'I3H')
			xyz = tuple(self.read(sp+k, 'i')[0] for k in (0x14, 0x10, 0x48))
			towers = self.read(0x20001fe0, '3i')
			change = tuple(v-last for v,last in zip(towers, self.previous))
			signed = tuple(v if flags & (1<<i) else -v for i,v in enumerate(steps))
			check(change == signed, 'queue deltas inconsistent', towers, change, signed)
			self.segments.append((xyz, towers, flags, tuple(steps)))
			self.previous = towers
		elif offset == 0x1f644:
			# Publish completed. Model a consumer that drains the queue.
			# Keep the firmware's write index. No interrupt timing is simulated.
			write, = self.read(0x20000cdc, 'I')
			cpu.mem_write(0x20000ce0, pack('II', 0, write))
		elif offset == 0x114e2:
			check(cpu.reg_read(reg.UC_ARM_REG_R0) == 1, 'queue rejected move')
		elif offset in (0x107b0, 0x27924, 0x23232, 0x2335a):
			raise RuntimeError(f'Unexpected service or motion error at {offset:#x}')

	def run(self, number, command):
		self.segments = []
		self.visits.clear()
		cpu = self.cpu
		cpu.mem_write(INPUT, command.encode('ascii') + b'\0')
		cpu.reg_write(reg.UC_ARM_REG_SP, S)
		cpu.reg_write(reg.UC_ARM_REG_LR, q.END|1)
		cpu.reg_write(reg.UC_ARM_REG_R0, INPUT)
		before = self.read(0x20001fa4, '4i')
		try:
			# Stop immediately after dispatch, before the hardware wait.
			cpu.emu_start((base+PARSER)|1, base+AFTER_COMMAND, count=12000000)
			check(cpu.reg_read(reg.UC_ARM_REG_PC) == base+AFTER_COMMAND, 'incomplete dispatch')
			check(0x14a30 in self.visits, 'no dispatch')
			end = self.read(0x20001fa4, '4i')
			if before[:3] != end[:3]:
				check(self.segments and self.segments[-1][0] == end[:3], 'missing final XYZ')
			if self.segments:
				check({0x1eaa0,0x114e2,0x1f644} <= self.visits, 'incomplete queue path')
				check((0x1fbc2 if self.single else 0x1fea4) in self.visits, 'unexpected math path')
			return dict(line=number, command=command, end=end, feed_bits=self.read(0x200020c4,'I')[0],
				position_bits=self.read(0x20001ffc, '3I'), segments=self.segments)
		except Exception as exc:
			where = cpu.reg_read(reg.UC_ARM_REG_PC)-base
			raise RuntimeError(f'{self.name} line {number} {command} at {where:#x}: {exc}') from exc

def compare(reference, actual, label):
	for key in ('line', 'command', 'end', 'position_bits', 'feed_bits'):
		if reference[key] != actual[key]:
			raise AssertionError(f"{label} line {reference['line']} {key}: {reference[key]} != {actual[key]}")
	for i, (a,b) in enumerate(zip_longest(reference['segments'], actual['segments']), 1):
		if a != b:
			raise AssertionError(f"{label} line {reference['line']} {reference['command']} "
				f"segment {i}: expected {a}, got {b}")

def check_detector(row):
	# A one-step regression must fail at the correct source line and segment.
	xyz, towers, flags, steps = row['segments'][0]
	changed = (xyz, (towers[0]+1, *towers[1:]), flags, steps)
	bad = dict(row, segments=[changed, *row['segments'][1:]])
	try:
		compare(row, bad, 'injected')
	except AssertionError as error:
		check(f"line {row['line']} {row['command']} segment 1:" in str(error))
		return
	raise AssertionError('one-step error was missed')

def run(directory, path=FIXTURE, old=None, new=None, trace=False, flat=False):
	q.MODE = 0x2000a44c
	raw = stock(directory, source[0])
	check(sha(Path('F103.candidate').read_bytes()) == GRID9)
	check(bool(old) == bool(new), 'supply both maps or neither')
	check(not (flat and old), 'choose flat or archived maps')
	legacy, dense = maps(old, new, flat)
	lines = list(commands(path))
	check(lines, 'no commands')
	OUT.mkdir(exist_ok=True)
	for single in (False, True):
		mode = 'single' if single else 'double'
		setups = {
			'stock5': ('stock', legacy), 'grid5': ('grid', legacy), 'test5': ('test', legacy),
			'grid9': ('grid', dense), 'test9': ('test', dense),
		}
		cpus = {k: Interpreter(v, raw, nv, single) for k,(v,nv) in setups.items()}
		result = {k: [] for k in setups}
		total = changed = largest = 0
		for number, cmd in lines:
			rows = {k: machine.run(number, cmd) for k,machine in cpus.items()}
			for key, baseline in [('grid5','stock5'),('test5','stock5'),('test9','grid9')]:
				compare(rows[baseline], rows[key], mode+' '+key)
			ref, calibrated = rows['stock5'], rows['grid9']
			if flat:
				compare(ref, calibrated, mode+' flat 5x5 vs 9x9')
			# Different calibrations can change tower heights. Compare the
			# underlying Cartesian commands and record the actual Z difference.
			check(ref['end'] == calibrated['end'], 'Cartesian endpoint', number)
			for a,b in zip(ref['segments'], calibrated['segments'], strict=True):
				check(a[0] == b[0], 'segment XYZ', number)
				delta = tuple(j-i for i,j in zip(a[1],b[1]))
				check(len(set(delta)) == 1, 'nonuniform tower change', number, delta)
				total += 1
				changed += int(delta[0] != 0)
				largest = max(largest, abs(delta[0]))
			for key in setups:
				result[key].append(rows[key])
		check(total > 0, 'no tower segments')
		if path == FIXTURE:
			check(total == 1072, 'stock fixture segment count changed', total)
			first = next(r for r in result['stock5'] if r['command'] == 'G0 X-52 Y-44 F3600')
			check_detector(first)
			check(first['end'] == (-4160,-3520,16,0) and first['feed_bits'] == q.bits(60))
			# The stock conversion of 1.25 mm at 95 steps/mm truncates to 118.
			check(result['stock5'][-1]['end'] == (0,0,16,118), 'fixture endpoint', result['stock5'][-1]['end'])
			if not (flat or old):
				check(changed > 0, 'different maps did not affect correction')
		print(f'PASS {mode}: {len(lines)} commands, {total} segments per image, '
			'zero differences with matching maps')
		print(f'5x5 vs 9x9: {changed} segments differ in height, max {largest} steps')
		if trace:
			data = dict(mode=mode, source_sha256=sha(path.read_bytes()),
				image_sha256={k:sha(raw if k == 'stock5' else v.m.binary) for k,v in cpus.items()},
				map_sha256=[sha(legacy), sha(dense)], runs=result)
			(OUT/f'trace-{mode}.json').write_text(json.dumps(data, separators=(',',':'))+'\n', encoding='utf-8')

if __name__ == '__main__':
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument('directory', type=Path)
	parser.add_argument('path', type=Path, nargs='?', default=FIXTURE)
	parser.add_argument('--old', type=Path)
	parser.add_argument('--new', type=Path)
	parser.add_argument('--trace', action='store_true')
	parser.add_argument('--flat', action='store_true', help='equal +4 steps on every node, compare all five runs')
	run(**vars(parser.parse_args()))
