# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4"]
# ///
"""Compare archived G33 L0 lists with the 2.5 and 2.6 F103 code, offline."""
from pathlib import Path
import argparse
import re
import mesh_test as q
from mesh_build import base, sha, stock, source
from optimize import GRID9

def points(path, spacing, half):
	pattern = r'^G33 X([-\d.]+) Y([-\d.]+) Z([-\d.]+)\s*$'
	rows = re.findall(pattern, path.read_text(encoding='utf-8-sig'), re.MULTILINE)
	values = {(float(x), float(y)): round(float(z)*80) for x,y,z in rows}
	axis = [i*spacing for i in range(-half, half+1)]
	order = [(x,y) for y in axis for x in axis]
	if len(rows) != len(order) or values.keys() != set(order):
		raise ValueError(f'Expected one complete {len(axis)}x{len(axis)} grid in {path}')
	return values, [values[xy] for xy in order]

def compare(directory, previous, current, x, y):
	q.MODE = 0x2000a44c
	old, legacy = points(previous, 42.5, 2)
	new, dense = points(current, 19, 4)
	a, b = q.Machine(source[0]), q.Machine(source[0])
	q.check(sha(b.binary) == GRID9)
	a.m.mem_write(base, stock(directory, source[0]))
	a.m.mem_write(q.E+0x546, q.pack('25i', *legacy))
	b.m.mem_write(0x20000100, q.pack('81h', *dense))
	q.check(b.call('storemap', 0x20000100) == 1, 'map rejected')
	for m, samples in ((a, old), (b, new)):
		q.check(m.read() == samples, 'G33 list differs after import')
		for (u,v), steps in samples.items():
			q.check(m.z(round(u*80), round(v*80), 16) == steps, u, v)
	for u in (-76, 76):
		for v in (-76, 76):
			corner = int((2*(new[u*.75,v]+new[u,v*.75])-new[u*.5,v]-new[u,v*.5])/2)
			q.check(new[u,v] == corner, 'corner differs from automatic extrapolation', u, v)
	measured = [z/80 for (u,v),z in new.items() if abs(u) != 76 or abs(v) != 76]
	print(f'77 measured points, min {min(measured):+.4f}, max {max(measured):+.4f} mm')
	print('Both maps reproduce all listed nodes. All four calculated corners match.')
	px, py = round(x*80), round(y*80)
	if px*px + py*py > 8000**2:
		raise ValueError('Choose a point within 100 mm of the center')
	before, after = (m.z(px, py, 16)/80 for m in (a, b))
	print(f'X {px/80:g}, Y {py/80:g}, Z 0.2 mm. Map correction in mm')
	print(f'2.5 {before:+.4f}    2.6 {after:+.4f}    difference {after-before:+.4f}')

if __name__ == '__main__':
	parser = argparse.ArgumentParser(description=__doc__)
	for name in ('directory', 'previous', 'current'):
		parser.add_argument(name, type=Path)
	for axis in ('x', 'y'):
		parser.add_argument(axis, type=float)
	compare(**vars(parser.parse_args()))
