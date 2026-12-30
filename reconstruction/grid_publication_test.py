# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Cancel a virtual survey at probe removal and check the map passed to the next file."""
from struct import pack
from unittest.mock import patch

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R1, UC_ARM_REG_R2
from controller_test import fixture, open_job, reach, touch
from diagnostic_f103 import check
from firmware_f103 import images, PREHOME
from native_survey_test import point
import reference_test as ref
from usb_f103 import unpack_slot

OLD = "SIM GRID 5X5 RIM 89 NEXT ON FILE "
NEW = "SIM GRID 6X6 RIM 0 NEXT OFF FILE "


def expected(grid, rim):
	heights = [0]*(grid*grid)
	for n in range(len(heights)):
		x, y, i = point(grid, rim, n)
		heights[i] = int((x-y)/800)
	return pack(f"<HH{len(heights)}h", grid, rim, *heights)


def replay(raw, slots, names, slot):
	_, syms = unpack_slot((PREHOME/(slot+".elf")).read_bytes(), slot)
	removed = 0
	maps = []

	def detach(u, pc, size, context):
		nonlocal removed
		removed += 1
		if removed == 2:
			# Deliver the next UART line before the interpreter processes EOF.
			# The per-job scan is complete. The controller still owns the old grid.
			b.empty = 0
			b.rx.extend((byte, 0) for byte in b"SIM CANCEL\n")

	def selected(u, pc, size, context):
		grid, rim = (5, 89) if not maps else (6, 0)
		want = expected(grid, rim)
		p = u.reg_read(UC_ARM_REG_R1)
		check(bytes(u.mem_read(p, len(want))) == want)
		maps.append(u.reg_read(UC_ARM_REG_R2))

	record = raw if slot == "A" else ref.slot_b(raw, slots["B"])
	with patch.object(ref, "IDENTITY", "FIRMWARE_NAME:OpenQ5 F103 DEV-14"), patch.object(ref, "REFERENCE", PREHOME):
		b = ref.ReferenceBoard(record, names, 0x8552 if slot == "A" else 0x9341)
		for name, fn in (("q5_exec_detach", detach), ("q5_exec_map", selected)):
			addr = syms[name] & ~1
			b.u.hook_add(UC_HOOK_CODE, fn, begin=addr, end=addr)
		b.boot(slot)
	job = b"G28\nG1 Z20 F3600\nG1 X89\nM25\nM323 S0\nM25\n"
	fixture(b, job)
	b.expect("SIM PROFILE grid=5 rim=89", "SIM ONLY QUEUED", "ok")
	check(" CONTACTS 25 " in reach(b, 3, limit=6000)[1] and removed == 1)
	b.expect("SIM MAP ON", OLD+"NONE", "ok")
	b.expect("SIM PROFILE grid=6", "SIM ONLY QUEUED", "ok")
	for _ in range(6000):
		rows = b.auto(0)
		if rows:
			break
	check(rows == ["ok"] and removed == 2, rows)
	check(" CONTACTS 36 " in b.summary("CANCELLED")[1])
	b.expect("SIM MAP?", OLD+"NONE", "ok")
	b.idle()

	def file_until_pause():
		touch(b, 85, 140)
		touch(b, 77, 66)
		open_job(b)
		return reach(b, 2, limit=6400)

	before = file_until_pause()
	b.expect("SIM MAP?", OLD+"ON", "ok")
	b.expect("SIM RESUME", "ok")
	check(reach(b, 2)[2] == before[2])
	b.expect("SIM MAP?", OLD+"OFF", "ok")
	b.expect("SIM CANCEL", "ok")
	b.summary("CANCELLED")
	b.expect("SIM MAP?", OLD+"OFF", "ok")
	b.idle()
	touch(b, 269, 20)

	b.expect("SIM PROFILE grid=6", "SIM ONLY QUEUED", "ok")
	check(" CONTACTS 36 " in reach(b, 3, limit=6000)[1] and removed == 3)
	b.expect("SIM MAP?", NEW+"NONE", "ok")
	file_until_pause()
	check(maps == [1, 0], maps)
	b.expect("SIM MAP?", NEW+"OFF", "ok")
	b.expect("SIM CANCEL", "ok")
	b.idle()
	b.closed()
	print("PASS", slot, "late cancel retained 25 enabled heights, replacement supplied 36 disabled heights", flush=True)


def verify(raw, slots, names):
	for slot in ("A", "B"):
		replay(raw, slots, names, slot)


if __name__ == "__main__":
	verify(*images(True, revision=14))
