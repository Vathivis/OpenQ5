# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Compare the offline editor with both slots of DEV-13 and DEV-14 and a modeled FAT32 card."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import controller_client as client
from controller_client_test import SplitCable
from firmware_f103 import images
import firmware_test as board
from machine import Machine, SRAM, require
from reference_test import slot_b
from two_pass_test import PrehomeBoard, TwoPassBoard
from usb_client import validate
from usb_f103 import PREFIX, SLOTS, unpack_slot
from usb_test import rejected


def cases():
	# Reject a truncated pair, duplicate key, extra byte or command. Preserve
	# mixed LF/CRLF and leading zeros, including a full 128-byte valid file.
	named = [b"", b"grid=05", b"grid=5\n", b"grid=5\r\n", b"grid=10\nrim=89\n", b"grid=5\rrim=89",
		b"grid=6\r\nrim=089\n", b"grid=13\nrim=89\r\n", b"\xef\xbb\xbfgrid=10", b"grid=10\n\n", b"grid=9\0",
		b"grid=9\ngrid=10", b"rim=89", b"rim=89\nrim=89\ngrid=8", b"\ngrid=7", b"grid="+b"0"*121+b"13",
		b"grid="+b"0"*122+b"13", b"grid=13\nM24\n"]
	for i in range(20):
		named.append(f"rim=089\r\ngrid=0{i}\n".encode())
	for data in (b"grid=10\r\nrim=89\n", b"rim=89\ngrid=5"):
		for i in range(len(data)):
			for c in range(256):
				named.append(data[:i]+bytes([c])+data[i+1:])
	return list(dict.fromkeys(named))


def editor(files):
	page = Path("tools/q5-grid.html").read_text(encoding="utf-8")
	core = page.split('<script id="grid-core">')[1].split("</script>")[0]
	# Execute the actual parser, serializer and projection. The DOM is not
	# needed here. Feed the exact bytes that the Save button puts in its Blob.
	harness = """
const files = JSON.parse(require("node:fs").readFileSync(0, "utf-8"));
const answers = files.map(file => {
	try {
		const p = parseProfile(new Uint8Array(file));
		return [p.grid, p.rim];
	} catch (error) {
		if (error.constructor !== Error || !error.message) throw error;
		return null;
	}
});
const profiles = [];
for (let n = 5; n <= 13; n++) {
	for (const r of [0, 89]) {
		const bytes = new TextEncoder().encode(profileText(n, r));
		const p = parseProfile(bytes);
		profiles.push([p.grid, p.rim, Array.from(bytes), survey(n, r)]);
	}
}
process.stdout.write(JSON.stringify([answers, profiles]));
"""
	result = subprocess.run(["node", "-e", core+harness], input=json.dumps(list(map(list, files))),
		text=True, stdout=subprocess.PIPE, check=True)
	return json.loads(result.stdout)


def compare_parser(model, name, slot, pairs):
	_, symbols = unpack_slot((model.output/(name+".elf")).read_bytes(), name)
	m = Machine({SLOTS[name]: bytes(PREFIX)+slot}, {})
	address, source = SRAM+0x200, SRAM+0x400
	empty = b"\xa5"*12
	yes = 0
	for data, expected in pairs:
		m.write(address, empty)
		m.write(source, data+b"\xbd")
		ok, = m.run(symbols["q5_parse"], [address, source, len(data)], list(range(13)), 1, 20000, 1)
		require(ok in (0, 1) and not m.events and bytes(m.cpu.mem_read(source, len(data)+1)) == data+b"\xbd")
		got = None
		if ok:
			got = [m.read(address), m.read(address+4)]
			require(m.string(m.read(address+8)) == b"Q5.CFG")
			yes += 1
		else:
			require(bytes(m.cpu.mem_read(address, 12)) == empty)
		require(got == expected, name, data, expected, got)
	require(yes == 25 and len(pairs) == 7435)
	print(f"PASS {name} {len(pairs)} profiles, {yes} valid, {len(pairs)-yes} invalid", flush=True)


def compare_files(model, name, raw, names, profiles):
	b = model(raw, names, 0x8552).boot(name)
	total = 0
	for i, (n, rim, data, points) in enumerate(profiles):
		require(n == 5+i//2 and rim == (0, 89)[i%2] and len(points) == n*n)
		require(bytes(data) == (f"grid={n}\n"+("rim=89\n" if rim else "")).encode())
		_, sector = board.profile(b, bytes(data), jobs=0)
		reply = b.command("M21")
		require("SD READY" in reply and f"Q5.CFG {len(data)} BYTES" in reply and b.card.addresses[-1] == sector)
		b.expect("M503", f"Q5 grid={n} rim={rim} source=Q5.CFG", "ok")
		# Compare the node order, X, Y and the map index after reversing odd rows.
		rows = ["NODE {index} X:{x} Y:{y}".format(**point) for point in points]
		b.expect("GRID?", "PREVIEW ONLY 80 UNITS/MM", *rows, "ok")
		total += len(points)
	require(len(profiles) == 18 and total == 1578)
	board.profile(b, b"grid=13\ngrid=13\n", jobs=0)
	require("Q5.CFG INVALID" in b.command("M21"))
	b.expect("GRID?", "NO PROFILE", "ok")
	b.expect("G33", "Error:Command disabled")
	b.expect("STATUS", board.LOCKS, "ok")
	require(not b.program and not b.erase)
	print(f"PASS {name} FAT32 import of all 18 editor files, {total} points, stale profile cleared", flush=True)


def compare_client(model, raw, names, profiles, pairs):
	for data, expected in pairs:
		try:
			values = list(client.grid_profile(data))
		except client.UpdateError:
			values = None
		require(values == expected, data, expected, values)
	# Exercise the file path before a serial adapter would be selected.
	base = ["grid", "--port", "MODEL"]
	saved = client.options(base)
	explicit = client.options(base+["--grid", "10", "--rim", "89"])
	require((saved.grid, saved.rim, explicit.grid, explicit.rim) == (None, 0, 10, 89))
	with TemporaryDirectory(dir=model.output) as folder:
		path = Path(folder)/"Q5.CFG"
		file = ["--profile", str(path)]
		for args in (["demo", "--port", "MODEL"]+file, base+file+["--grid", "7"],
				base+file+["--rim", "0"], base+["--rim", "89"]):
			rejected(client.options, args)
		for bad in (b"grid=7\nM24\n", b"grid=10\r", b"grid="+b"0"*122+b"10"):
			path.write_bytes(bad)
			rejected(client.options, base+file)
		for n, rim, data, _ in profiles:
			path.write_bytes(bytes(data))
			args = client.options(base+file)
			require((args.grid, args.rim) == (n, rim))

	# Use the last editor profile for a temporary survey. The card must
	# still report a different, unchanged configuration after 169 contacts.
	b = model(raw, names).boot()
	board.profile(b, b"grid=7\n", jobs=0)
	require("SD READY" in b.command("M21"))
	b.expect("M503", "Q5 grid=7 rim=0 source=Q5.CFG", "ok")
	starts = b.card.starts
	cable = SplitCable(b)

	def advance(dt):
		require(dt == .5)
		for _ in range(600):
			b.tick_us(0)

	result = client.run(cable.client(), args.action, grid=args.grid, rim=args.rim,
		pause=advance, report=lambda *args: None)
	require(result.contacts == 169 and result.steps[3] == 0 and b.card.starts == starts)
	require([line for line in cable.records if line.startswith(b"SIM ")] == [b"SIM PROFILE grid=13 rim=89\n"])
	b.expect("M503", "Q5 grid=7 rim=0 source=Q5.CFG", "ok")
	b.expect("SIM MAP?", "SIM GRID 13X13 RIM 89 NEXT OFF FILE NONE", "ok")
	b.idle()
	print("PASS PC file check, split serial reads, 169 temporary contacts, unchanged card profile", flush=True)
	if model is PrehomeBoard:
		# The real DEV-14 board used the default card profile and an
		# editor file with a different point count and second ring.
		b = model(raw, names, 0x8552).boot()
		b.expect("M503", board.DEFAULT, "ok")
		b.expect("SIM MAP?", "SIM GRID NONE", "ok")
		cable = SplitCable(b)
		starts = b.card.starts
		grid, rim = client.grid_profile(next(bytes(d) for n, r, d, _ in profiles if (n, r) == (9, 89)))
		result = client.run(cable.client(), "grid", grid=grid, rim=rim, pause=advance, report=lambda *args: None)
		require(result == client.Result("GRID 9X9 RIM 89", "COMPLETE", 3, 2, 214179, 268579, 81, 8,
			(170906, 164366, 134760, 0), 0, 0), result)
		require(b.card.starts == starts and [s for s in cable.records if s.startswith(b"SIM ")] ==
			[b"SIM PROFILE grid=9 rim=89\n"])
		b.expect("M503", board.DEFAULT, "ok")
		b.expect("SIM MAP?", "SIM GRID 9X9 RIM 89 NEXT OFF FILE NONE", "ok")
		b.idle()
		print("PASS DEV-14 Q5 hardware report, 81 modeled contacts with unchanged defaults", flush=True)


def run():
	files = cases()
	answers, profiles = editor(files)
	pairs = list(zip(files, answers, strict=True))
	for revision, model in ((13, TwoPassBoard), (14, PrehomeBoard)):
		raw, slots, names = images(True, revision=revision)
		for name, slot in slots.items():
			validate(name, slot, f"dev-{revision}")
			compare_parser(model, name, slot, pairs)
			compare_files(model, name, raw if name == "A" else slot_b(raw, slot), names, profiles)
		compare_client(model, raw, names, profiles, pairs)
		print(f"PASS DEV-{revision} in both slots", flush=True)


if __name__ == "__main__":
	require(len(sys.argv) == 1)
	run()
