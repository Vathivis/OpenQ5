# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Check ring survey admission, linked reports, ADC transfers and both routes offline."""
from struct import pack, pack_into
from unittest.mock import patch

from elftools.elf.elffile import ELFFile
from unicorn import arm_const as arm

from diagnostic_f103 import check
import dma_board_test as dma
import fast_board_test as fast
from firmware_bench_test import WATCHDOG
from firmware_f103 import RINGS, images
import panel_window_test as panel
from relaxed_board_test import heartbeat
import relaxed_client_test
import relaxed_home_test
import rings_client_test as client
import rings_route_test
from usb_f103 import PREFIX, SLOTS


def admission(image):
	for mode in ("RINGS", "GRID"):
		b = fast.fixture(image, "A", "LOWER")
		b.tests = {"LOWER": mode}
		for bad in ("BENCH RINGS 208", "BENCH RINGS 10", "G29", "M104 S60"):
			b.expect(bad, "Error:Command disabled")
		rows = b.send(budget=100_000_000)
		check(rows == ["CHECKING LOCKED", "Error:Bench blocked CHECK PROBE"], rows)
		check(not b.watch and not b.edges and not b.enabled and not b.dma.records)
		pack_into("<h", b.bus.bytes, 893, 27)
		fast.recheck(b.bus.bytes)
		rows = b.send()
		check(rows == ["CHECKING LOCKED", "Error:Bench blocked "+mode+" PROFILE"], rows)
		check(not b.watch and not b.edges and not b.enabled and not b.dma.records)
		b.dma_idle()

	b = fast.fixture(image, "B", "LOWER", "rings DMA stop")
	b.tests = {"LOWER": "RINGS"}
	check(b.sample_probe(8, 8, 0, 0) == "PROBE OPEN HITS 1  RELEASES 1")
	before = bytes(b.bus.bytes)
	b.dma.inject("transfer second", group=64)
	rows = b.send(budget=170_000_000)
	check(rows[:3] == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL"] and rows[5] == "START", rows)
	check(rows[11] == "RINGS IN:0 XY:0 DOWN:0 UP:0 OUT:0 COUNT:0", rows)
	check(rows[-1] == "ABORT GROUPS 64 LOCKED RESET" and rows[-2].endswith(" GUARD ADC DMA"), rows)
	check(len(b.groups) == 64 and not any(s.startswith(("ROW ", "RING ")) for s in rows))
	check(bytes(b.bus.bytes) == before and not b.heat)
	b.dma_idle()
	fast.disarmed(b)
	print("PASS both profile and probe gates, RINGS approval and DMA abort before group 65, no heights", flush=True)


def symbols(slot, directory):
	# The executor has a different local function also named finish.
	result = {}
	unit = ""
	with (directory/(slot+".elf")).open("rb") as f:
		for symbol in ELFFile(f).get_section_by_name(".symtab").iter_symbols():
			if symbol.entry.st_info.type == "STT_FILE":
				unit = symbol.name
			elif unit in ("bench.c", "bench_clock.c", "main.c"):
				result[symbol.name] = symbol.entry.st_value
				if symbol.name == "reference":
					result["size"] = symbol.entry.st_size
	return result


def report(image, slot, completed):
	# Test the real linked shutdown and UART formatting without replaying
	# 430,000 time intervals in the slower peripheral model. Only the parked
	# survey comes from the full route. Home and timing counters are fixtures.
	snapshot, layout, heights, edges, ticks = completed
	size, counts, grid, route, link, destination, values = layout
	s = symbols(slot, fast.Fast.output)
	check(size == s["size"] and grid+len(snapshot) <= size)
	base = s["reference"]+grid
	phases = ((22617, 19006, 13763), (160,)*3, (159, 162, 160), (186, 178, 160), (640,)*3)
	home = sum(map(max, phases))
	expected = client.ring_rows(heights)

	thermal = ("hot", "stale") if fast.Fast.release_id in ("dev-25", "dev-26", "dev-27", "dev-28", "dev-29") else ()
	for fault in ("", "height", "input", "mode", *thermal):
		b = fast.fixture(image, slot)
		u = b.u
		u.mem_write(base, snapshot)
		b.put(base+link, base+route, 4)
		b.put(base+destination, base+values, 4)
		u.mem_write(s["reference"]+counts, b"".join(pack("<3I", *phase) for phase in phases))
		u.mem_write(s["scan"], pack("<7I", home+15+ticks, 0, 350, 11, 0, 0, 0))
		u.mem_write(s["intervals"], pack("<3I", 0, 119, 100))
		u.mem_write(s["duration"], pack("<3I", 0, 75565, 62500))
		b.put(s["longest"], 924, 4)
		reason = SLOTS[slot]+PREFIX+image[1][slot].index(b"OK\0")
		b.put(s["reason"], reason, 4)
		if fault == "height":
			b.put(base+values+2*207, 0, 2)
		if fault == "input":
			b.contacts = 8
		mode = 6 if fault == "mode" else 7
		if fault in thermal:
			# Synthetic regulator history and soak. The completed grid above
			# and the final lock, serialization and PC checks are real code.
			mode = 9
			b.put(s["bed"]+12, 1080000-(126 if fault == "stale" else 0), 4)
			u.mem_write(s["bed"]+160, pack("<23I", 2, 0, 0, 0, 0, 1080000, 400000, 0,
				130000, 310000, 0, 0, 0, 7701, 5005650, 105, 165, 150, 165, 650, 655, 645, 655))
		b.phase, b.watch, b.empty = "run", WATCHDOG.copy(), 0
		b.tx.clear()
		# Enter finish(app, ok, mode, groups) at the report boundary.
		for i, value in enumerate((s["app"], 1, mode, home+edges)):
			u.reg_write(arm.UC_ARM_REG_R0+i, value)
		u.emu_start(s["finish"] | 1, 0, count=3_000_000)
		rows = bytes(b.tx).decode("ascii").splitlines()
		check(b.reset_pending and not b.enabled and not b.edges, rows[-2:])
		b.dma_idle()
		if fault in thermal:
			from bed_client_test import hot_rows, wire as heated_wire
			live = hot_rows()
			summary = next(i for i, row in enumerate(live) if row.startswith("BED MS:"))
			check(rows[0] == live[summary], rows[0])
			if fault == "hot":
				check(rows[1:-2] == expected[6:-2] and rows[-1] == expected[-1], rows)
				check(heated_wire(live[:summary]+rows).run() == heights)
				check(len(b.tx)*10 < 115200//4)
				continue
			check(rows[-2].endswith("GUARD BED FINAL"))
			rows = rows[1:]
		if fault:
			check(rows[5].endswith(" COUNT:0") and rows[-1].startswith("ABORT GROUPS "), rows)
			check(not any(row.startswith(("ROW ", "RING ")) for row in rows))
		else:
			check(rows[:-2] == expected[6:-2] and rows[-1] == expected[-1], rows)
			wire = relaxed_client_test.RelaxedBench("rings", expected[:6]+rows, release=b.release_id)
			check(wire.run() == heights)
			check(len(b.tx)*10 < 115200//4)
	print("PASS", slot, "linked report to PC, all 208 values, corrupt final contact, input and mode stops", flush=True)
	if thermal:
		print("PASS", slot, "linked HOTRINGS report to PC, stale controller hides all contacts", flush=True)


def controls(image):
	class DmaPanel(panel.Panel, dma.Board):
		pass

	relaxed_home_test.run(RINGS/"A.elf", revision=22)
	with patch.object(panel, "Panel", DmaPanel):
		for slot in ("A", "B"):
			for end in (panel.MINUTE-1, panel.MINUTE):
				panel.replay(image, 22, slot, end)
		panel.replay(image, 22, "B", panel.MINUTE-1, input_fault=True)
	fast.refusals(image)
	fast.active_stops(image)
	b, rows = fast.motion(image, "A", "overdue")
	check(len(b.groups) == 64 and rows[-1] == "ABORT GROUPS 64 LOCKED RESET", rows)
	check(rows[-2].endswith(" GUARD HOME DEADLINE"), rows)
	b.dma_idle()
	print("PASS excessive planning delay prevented group 65", flush=True)


def verify(image):
	client.verify()
	relaxed_client_test.verify(revision=22)
	completed = rings_route_test.run()
	with patch.object(fast, "Fast", dma.Board), patch.object(fast, "IDENTITY", dma.IDENTITY):
		for slot, data in image[1].items():
			heartbeat(slot, data, RINGS)
			report(image, slot, completed)
		admission(image)
		controls(image)
	dma.verify(image)


if __name__ == "__main__":
	verify(images(True, revision=22))
