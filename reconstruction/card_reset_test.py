# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Check the pre-reset FAT32 scan with synthetic directory entries in the linked ARM slots."""
from struct import pack_into
from unittest.mock import patch

from firmware_f103 import images, TWO_PASS, PREHOME
from machine import require
import reference_test as ref
from two_pass_test import TwoPass

OK = ("CHECKING LOCKED", "COLD INPUTS OPEN SETTINGS OK SD OK", "ok")
BLOCKED = ("CHECKING LOCKED", "Error:Bench blocked CHECK SD BEFORE RESET")


def layout(b, name, ext=b"BIN", used=0, attr=32, short=b"ROBIN_~2"):
	start, _ = ref.board.profile(b, b"grid=9\nrim=89\n", jobs=used)
	j = used+5

	def row(i):
		sector = b.card.sectors[start+(i//16 if i < 128 else 40)]
		pos = i%16*32
		return memoryview(sector)[pos:pos+32]

	# Each long entry contains at most 13 UTF-16 code units.
	# All fixture characters are in the basic multilingual plane.
	n = (len(name)+12)//13
	alias = short+ext
	require(len(alias) == 11 and j+n <= 128)
	if j+n == 128:
		# The fixture links root cluster 2 to cluster 7. Keep Q5.CFG after the alias.
		row(129)[:] = row(128)
	checksum = 0
	for c in alias:
		checksum = (((checksum & 1) << 7)+(checksum >> 1)+c) & 255
	codes = [ord(x) for x in name]+[0]+[65535]*12
	for i in range(n, 0, -1):
		r = row(j)
		r[:] = bytes(32)
		r[0] = i | (64 if i == n else 0)
		r[11] = 15
		r[13] = checksum
		for off, code in zip((1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30), codes[13*(i-1):]):
			pack_into("<H", r, off, code)
		j += 1
	r = row(j)
	r[:] = bytes(32)
	r[:11] = alias
	r[11] = attr
	pack_into("<HI", r, 26, 201, 420000)
	return start


def boot(raw, slots, names, revision, slot):
	path = TWO_PASS if revision == 13 else PREHOME
	identity = f"FIRMWARE_NAME:OpenQ5 F103 DEV-{revision}"
	record = raw if slot == "A" else ref.slot_b(raw, slots["B"])
	with patch.object(ref.board, "IDENTITY", identity), patch.object(TwoPass, "output", path):
		b = TwoPass(record, names, "LOWER", "noise").boot(slot)
	b.put(ref.RCC+0x24, 1 << 29, 4)
	b.sensors.inputs.update({10: 3944, 11: 3936})
	b.dry_clock = 12000000
	return b


def refuse(b, start):
	for action in ("BENCH WATCH", "BENCH REFERENCE"):
		before = b.card.starts
		b.expect(action, *BLOCKED)
		require(b.card.starts == before+1 and start+199*8 not in b.card.addresses)
		require(not b.watch and not b.reset_pending and not b.groups and not b.enabled and not b.heat)
		require(not b.erase and not b.program)


def verify(prior, candidate):
	# A historical comparison must use the status request only.
	old = boot(*prior, 13, "A")
	layout(old, "Původní.bin")
	old.expect("BENCH?", *OK)
	require(not old.watch and not old.enabled and not old.heat)
	for slot in ("A", "B"):
		b = boot(*candidate, 14, slot)
		for name, ext, used, attr in (
			("Robin_nano.bin", b"BIN", 0, 32),
			("RoBiN_NaNo.BiN", b"OLD", 0, 34),
			("Původní.bin", b"BIN", 0, 32),
			("Původní.bin", b"OLD", 0, 34),
			("Původní.txt", b"BIN", 0, 32),
			("B"*64+".bIn", b"OLD", 35, 32),
			("Původní Q5.bin", b"BIN", 8, 32),   # short entry at row 15
			("Původní Q5.bin", b"BIN", 120, 34), # short entry at row 127
			("Původní Q5.bin", b"OLD", 121, 32), # long name and alias in separate clusters
		):
			refuse(b, layout(b, name, ext, used, attr))
		refuse(b, layout(b, "", short=b"R\x81BIN_~2"))
		layout(b, "Původní.gcode", b"GCO")
		b.expect("M20", "Begin file list", "End file list", "ok")
		b.expect("BENCH?", *OK)
		# A new card can add or remove a pending update between scans.
		refuse(b, layout(b, "Původní.bin"))
		layout(b, "Původní.bin.old", b"OLD")
		b.expect("BENCH?", *OK)
		# The first root cluster is full. A broken link must not look
		# like a clean directory end with a missing configuration.
		for link in (0, 1, 100002, 0x0ffffff0, 0x0ffffff7):
			start, _ = ref.board.profile(b, b"grid=9\nrim=89\n")
			pack_into("<I", b.card.sectors[2080], 8, link)
			refuse(b, start)
			b.expect("M503", ref.board.INVALID, "ok")
		for link in (0x0ffffff8, 0x0fffffff):
			pack_into("<I", b.card.sectors[2080], 8, link)
			b.expect("BENCH?", *OK)
			b.expect("M503", ref.board.DEFAULT, "ok")
		pack_into("<I", b.card.sectors[2080], 8, 7)
		b.expect("BENCH?", *OK)
		b.expect("M503", "Q5 grid=9 rim=89 source=Q5.CFG", "ok")
		start = layout(b, "notes.txt", b"TXT", used=35)
		b.card.fail_lba = start+2
		refuse(b, start)
		b.expect("M20", "SD DIRECTORY ERROR", "Error:Card unavailable")
		b.card.fail_lba = None
		files = b.command("M20")
		require(len(files) == 36 and files[32] == "PLATE031.GCO" and files[-2] == "Warning:List truncated")
		b.expect("BENCH?", *OK)
		b.expect("STATUS", ref.board.LOCKS, "ok")
		b.check_card_state()
		require(not b.watch and not b.reset_pending and not b.groups and not b.enabled and not b.heat)
		require(not b.erase and not b.program)
		print("PASS", slot, "pending updates, unreadable directory, panel filtering and rescan before reset", flush=True)


if __name__ == "__main__":
	verify(images(True, revision=13), images(True, revision=14))
