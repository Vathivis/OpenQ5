"""Build the offline F103 experiment on the exact, reproducible GRID9 baseline."""
import io
import json
from pathlib import Path
import sys

from elftools.elf.elffile import ELFFile
from mesh_build import base, build, sha, source, zig

OUT = Path('build')
IMAGE = OUT / 'F103-dev'
GRID9 = '46b5c7795231f36910e5fdd1bac1a5ede0064f4c08ffc5ee81f8f80ec5f76bbf'
GRID9_F4 = '15d87246857130b37f9a5efe13244ab5aa4805cb8e584b0990ad5c9cea99154b'
# All offsets here are physical offsets in the F103 file, with no build correction.
SINGLE = (0x1bd34, 0x1bdca, 0x1be50, 0x1e612, 0x1e6b2, 0x1e73c, 0x1faa6, 0x1fb3c, 0x1fbc2)
WIDE = (0x1bf76, 0x1c04c, 0x1c124, 0x1e838, 0x1e916, 0x1e9e6, 0x1fcee, 0x1fdc8, 0x1fea4)
TARGETS = {
	'original_sqrtf': 0x3811c, 'original_sqrt': 0x317c8,
	'__aeabi_d2iz': 0x24e38, '__aeabi_dadd': 0x31560,
	'is_window': 0x443f2, 'set_label': 0x49ff4, 'preflight': 0x1a048,
}
TAIL, LIMIT = 0x73418, 0x73800

def layout():
	slots = {'check': (0x196d0, 4), 'begin': (0x19742, 4), 'accepted': (0x19ffe, 4)}
	targets = dict(TARGETS)
	for i, start in enumerate(SINGLE, 1):
		slots[f's{i}'] = (start, 4)
	for i, start in enumerate(WIDE, 1):
		slots[f'd{i}'] = (start, 12)
		targets[f'resume_d{i}'] = start + (16 if i <= 6 else 20)
	lines = ['ENTRY(survey_with_progress)']
	for name, offset in targets.items():
		lines.append(f'{name} = {base+offset+1:#x};')
	lines.append('SECTIONS {')
	for name, (offset, _) in sorted(slots.items(), key=lambda item: item[1]):
		lines.append(f'.{name} {base+offset:#x} : {{ *(.site.{name}) }}')
	lines.append(f'.fast {base+TAIL:#x} : {{ *(.text*) *(.rodata*) }}')
	lines.append('/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment*) *(.note*) }\n}')
	(OUT/'fast.ld').write_text('\n'.join(lines)+'\n', encoding='utf-8')
	return slots

def optimize():
	v26 = Path('F103.candidate').read_bytes()
	original = json.loads(Path('F103.json').read_text(encoding='utf-8'))
	if sha(v26) != GRID9 or original['output'] != GRID9 or len(v26) != 0x73412:
		raise ValueError('Rebuild the verified 2.6 F103 image before applying these changes')
	OUT.mkdir(exist_ok=True)
	slots = layout()
	objects = []
	for src in ('sites.S', 'motion.c', 'progress.c'):
		obj = str(OUT/(src+'.o'))
		zig('clang', '--target=thumbv7m-none-eabi', '-mcpu=cortex-m3', '-mthumb',
			'-mfloat-abi=soft', '-O2' if src == 'motion.c' else '-Oz', '-ffreestanding', '-fno-builtin', '-fno-unwind-tables',
			'-fno-stack-protector', '-Wall', '-Werror', '-c', src, '-o', obj)
		objects.append(obj)
	elf = IMAGE.with_suffix('.elf')
	zig('ld.lld', '-T', str(OUT/'fast.ld'), '-o', str(elf), *objects, '--fatal-warnings')
	e = ELFFile(io.BytesIO(elf.read_bytes()))
	data = bytearray(v26)
	changes = []
	def patch(name, start, payload):
		if start > len(data) or start+len(payload) > LIMIT:
			raise ValueError(('Outside image bounds', name, hex(start), len(payload)))
		if any(start < int(off,16)+size and int(off,16) < start+len(payload) for _,off,size in changes):
			raise ValueError(('Overlapping edits', name))
		data[start:start+len(payload)] = payload
		changes.append([name, hex(start), len(payload)])
	patch('alignment', len(data), b'\xff'*(TAIL-len(data)))
	for sec in e.iter_sections():
		if not sec.data_size or not sec['sh_flags'] & 2:
			continue
		start = sec['sh_addr'] - base
		name = sec.name[1:]
		if sec['sh_flags'] & 1 or sec['sh_type'] != 'SHT_PROGBITS':
			raise ValueError(('Unexpected writable or uninitialized data', name))
		if name == 'fast':
			if start != TAIL:
				raise ValueError('Unexpected extension location')
		elif slots.pop(name) != (start, sec.data_size):
			raise ValueError(('Incorrect site', name))
		patch(name, start, sec.data())
	if slots or len(data) <= TAIL:
		raise ValueError(('Missing section', slots))
	patch('padding', len(data), b'\xff'*(-len(data) % 8))
	for name, value in [('M115', b'Q5-2.6-GRID9-F103'), ('About', b'VERSION: 2.6')]:
		if v26.count(value) != 1:
			raise ValueError('Unexpected identity')
		patch(name, v26.index(value), value.replace(b'2.6', b'2.7').replace(b'GRID9', b'TEST9'))
	symbols = {s.name: s['st_value'] & ~1 for s in e.get_section_by_name('.symtab').iter_symbols()
		if s['st_info']['type'] == 'STT_FUNC'}
	report = dict(input=GRID9, output=sha(data), changes=changes, symbols={**original['symbols'], **symbols})
	IMAGE.with_suffix('.candidate').write_bytes(data)
	IMAGE.with_suffix('.json').write_text(json.dumps(report, indent='\t')+'\n', encoding='utf-8')
	print('F103 TEST9', len(data), sha(data), 'remaining bytes', LIMIT-len(data))

if __name__ == '__main__':
	build(Path(sys.argv[1]), source[0])
	optimize()
