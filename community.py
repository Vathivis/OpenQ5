# /// script
# requires-python = ">=3.11"
# dependencies = ["pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Build and check Q5 community firmware locally, or preview a new SD config."""
import argparse
import json
import math
from pathlib import Path

import community_test as tests
import grid10
import mesh_test as q
from mesh_build import build, sha, source, stock
from mesh_test import Machine, check
from optimize import GRID9
import patches
from sd_fixture import attach, test_files

GRID10 = "18668bfa882658acdbe141eb7e58f48bc131cf20350e2ed31c216ae1ede8d674"
OUT = Path("build/community")


def plot(points, n, edge):
	"""Plot actual ARM survey coordinates, with the first and last moves marked."""
	label = "89 and 95 mm outer rings" if edge else "Uniform radial spacing"
	svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="640" height="730" viewBox="0 0 640 730">',
		'<rect width="640" height="730" fill="#f7fafb"/>',
		'<g text-anchor="middle" fill="#163341" font-family="Segoe UI, sans-serif">',
		f'<text x="320" y="38" font-weight="600" font-size="24">Q5 · {n} × {n} · {len(points)} readings</text>',
		f'<text x="320" y="66" font-size="17">{label}</text>',
		'<g transform="translate(320 386) scale(2.85 -2.85)">',
		'<circle r="100" fill="white" stroke="#90a5af" stroke-width=".5"/>',
		'<path d="M-100 0H100M0 -100V100" stroke="#bbccd3" stroke-width=".4"/>']
	for radius in sorted({round(math.hypot(x,y),1) for x,y in points} - {0}):
		svg.append(f'<circle r="{radius}" fill="none" stroke="#97bcbf" stroke-width=".45"/>')
	for i,(x,y) in enumerate(points,1):
		color = "#00766d" if math.hypot(x,y)<88 else "#2857a1"
		svg.append(f'<circle cx="{x}" cy="{y}" r="1.75" fill="{color}">'
			f'<title>#{i} · X {x} mm, Y {y} mm</title></circle>')
	svg.append('</g>')
	for (x,y),label in [(points[0],"Start"), (points[-1],"End")]:
		svg.append(f'<text x="{320+x*2.85}" y="{386-y*2.85+(-13 if y>0 else 21)}" '
			f'font-size="15" font-weight="600">{label}</text>')
	svg.append('<text x="320" y="709" font-size="15">Simulated positions · X right · Y up · 95 mm probe radius</text></g></svg>')
	(OUT/"probes.svg").write_text("\n".join(svg)+"\n",encoding="utf-8")


def preview(config):
	data = config.read_bytes()
	m = Machine(tests.IMAGE)
	if len(data)>64 or not (layout := tests.parse(m,data)):
		raise ValueError("Invalid Q5.CFG. Use grid=5 through grid=10 and optionally rim=89 on its own line.")
	n, edge = layout&15, bool(layout&16)
	reads = attach(m,data,fat32=True)
	check(m.survey()==1 and m.probes==tests.positions(n,edge), "SD survey mismatch")
	check(m.read(4)==Machine(tests.IMAGE,m.nv).read(4))
	print(f"{config} selects {n} x {n}, {len(m.probes)} measurements, "
		f"{'89 and 95 mm outer rings' if edge else 'uniform radial spacing'}.")
	# Show the actual simulated moves in their survey order.
	rows = ["order,x_mm,y_mm,radius_mm"]
	for i,(x,y) in enumerate(m.probes,1):
		rows.append(f"{i},{x:.4f},{y:.4f},{math.hypot(x,y):.4f}")
	OUT.mkdir(exist_ok=True,parents=True)
	plot(m.probes,n,edge)
	(OUT/"probes.csv").write_text("\n".join(rows)+"\n",encoding="utf-8",newline="\n")
	report = dict(board="F103",image=m.report["output"],config_sha256=sha(data),
		grid=n,rim_mm=89 if edge else None,measurements=len(m.probes),simulated_sector_reads=reads)
	(OUT/"preview.json").write_text(json.dumps(report,indent="\t")+"\n",encoding="utf-8")
	print("Simulated probe positions:",OUT/"probes.csv",OUT/"probes.svg")
	return m


def verify(directory):
	raw = stock(directory,source[0])
	build(directory,source[0])
	check(sha(Path("F103.candidate").read_bytes())==GRID9, "GRID9 changed")
	build(directory,source[0],grid10=True)
	check(sha(Path(grid10.IMAGE[3]+".candidate").read_bytes())==GRID10, "GRID10 changed")
	build(directory,source[0],community=True)
	tests.image_check(raw)
	tests.legacy_output(raw)
	tests.coordinates()
	tests.config_check()
	test_files()
	tests.surveys()
	tests.failures()
	tests.values()
	tests.motion(raw)


def main():
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("directory",type=Path,nargs="?",help="folder with Q5.zip")
	parser.add_argument("--config",type=Path,default=Path("Q5.CFG"))
	parser.add_argument("--preview",action="store_true",help="test settings with an existing checked build")
	args = parser.parse_args()
	q.MODE = 0x2000a44c
	if args.preview:
		receipt = OUT/"verified.json"
		if not receipt.exists() or json.loads(receipt.read_text(encoding="utf-8"))["output"] != sha(
				Path(patches.NAME+".candidate").read_bytes()):
			parser.error("Build and check the community patch first.")
	else:
		if not args.directory:
			parser.error("Supply the directory with Q5.zip or use --preview.")
		verify(args.directory)
	try:
		m = preview(args.config)
	except ValueError as exc:
		parser.error(str(exc))
	if not args.preview:
		report = dict(m.report,board="F103",tested="emulator only",size=len(m.binary),
			stock_page_end=0x73800,limit=patches.LIMIT)
		(OUT/"verified.json").write_text(json.dumps(report,indent="\t")+"\n",encoding="utf-8")
		print("Offline checks passed:",patches.NAME+".candidate",len(m.binary),sha(m.binary))
		print("Experimental image. Bootloader, SD registration and hardware tests are pending.")


if __name__ == "__main__":
	main()
