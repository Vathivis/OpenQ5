"""Compare the mapped restart with a saved job, including a failed move scan."""
from pathlib import Path

from board_link import fingerprint
from display_print_test import PRINT
from machine import difference, require
from sd_blocks import LOCKS, VOLUME
from sd_board_mount import NAMES, Volume, compare, models
from sd_board_resume import DONE, JOB, MOVE, ResumeBoard
from sd_files import FILE, POSITION, link as fat_link
from sd_names import short_entry
from sd_position import ACTIVE, CURRENT, OFFSET, RECORD
from sd_reopen import STATUS
from thermal_board_test import ROOM, TIM4, ThermalBoard, bits, h, link, pwm

REFERENCE = Path(__file__).with_name("thermal_resume_targets.tsv")
TRIGGER = b"M999 S1\n"
SCANNED = TRIGGER+MOVE+b"M106 S45\nM114\n"
NO_MOVE = TRIGGER+b"M104 S230\nG1 Z1 F90\n"
RECORD_LINE = b"P:0|T0:200.00|B:65.00|FanSp:0|h:0|m:0|Z:0.50|F:10.00|C:0|"
REPORT = b"M105\nok 0\r\nT:25.00 "
HOT = REPORT+b"/200 B:25.00 /65 B@:255 @:255\r\n"
COLD = REPORT+b"/0 B:25.00 /0 B@:0 @:0\r\n"


def volume(clusters, data, targets):
	vol = Volume(clusters, 1, 2048)
	root = bytearray(vol.blocks[vol.root])
	fat = bytearray(vol.blocks[vol.first])
	# Use the same printable fields as the saved job from the service
	# test. Both files are supplied inputs for both application links.
	record = RECORD_LINE if targets else RECORD_LINE.replace(b"200.", b"0.").replace(b"65.", b"0.")
	for i, (name, contents) in enumerate(((b"PRINT   GCO", data), (b"MKS_PFT SYS", record.ljust(100, b"\0")))):
		cluster = 5+i
		at = 32*(i+1)
		root[at:at+32] = short_entry(name, cluster, len(contents))
		fat_link(fat, vol.fat, cluster, 0xfffffff)
		vol.blocks[vol.data+cluster-2] = contents.ljust(512, b"\0")
	vol.blocks[vol.root] = bytes(root)
	vol.blocks[vol.first] = vol.blocks[vol.first+vol.width] = bytes(fat)
	return vol


def medium(b, media, deleted):
	vol = b.volume
	actual = [n for write, n, size, error in b.disk.transfers if write]
	if not deleted:
		require(not actual and b.disk.blocks == media)
		return
	writes = [vol.root, vol.first, vol.first+vol.width]
	if vol.fat == 3:
		writes.append(vol.base+1)
	require(actual == writes)
	require({n for n in b.disk.blocks if b.disk.blocks[n] != media.get(n)} == set(writes))
	root = bytearray(media[vol.root])
	root[64] = 0xe5
	require(b.disk.blocks[vol.root] == root)
	expected = bytearray(media[vol.first])
	fat_link(expected, vol.fat, 6, 0)
	require(b.disk.blocks[vol.first] == b.disk.blocks[vol.first+vol.width] == expected)


def check(b, scenario, phase):
	m = b.m
	loaded = scenario != "deleted"
	opened = scenario not in ("blank", "deleted")
	scan = scenario in ("paused", "zero")
	hot = scenario in ("paused", "eof")
	require(not m.read(FILE+ACTIVE, 1) and m.read(STATUS, 1) == (4 if scan else 0))
	require(not m.read(PRINT+5, 1) and m.read(LOCKS+10, 2) == int(opened))
	require(not m.read(LOCKS+12))
	require(m.read(CURRENT+8) == bits(0.5 if loaded else 0))
	require(m.read(RECORD, 1) == b.eeprom[0x44c] == (0xa9 if scenario in ("eof", "deleted") else 0xa8))
	require(m.read(RECORD+0x1f, 1) == (0 if scenario == "zero" else 65))
	require(m.read(RECORD+0x20, 2) == (0 if scenario == "zero" else 200))
	require(m.read(FILE) == m.read(LOCKS) == (VOLUME if opened else 0))
	offset = len(TRIGGER) if scan else (len(NO_MOVE) if opened else 0)
	require(m.read(FILE+OFFSET) == m.read(POSITION) == offset)
	require(not m.read(link.motor.COUNT) and link.pulses(m.events) == (0, 0, 0, 0))
	require(m.read(h.FIRST+12) == bits(200 if hot else 0) and m.read(h.BED+12) == bits(65 if hot else 0))
	require(m.read(h.DUTY, 2) == (0xffff if hot and phase else 0))
	require(m.read(pwm.LATCH, 2) == (0xffff if hot and phase >= 2 else 0))
	edges = [e for e in m.events if e[0] == "write"
		and any(e[1] == port and e[3] & bit for port, bit in pwm.PORTS[:2])]
	require(edges == ([("write", p, 4, bit) for p, bit in pwm.PORTS[:2]]*(0, 0, 2, 1, 0)[phase] if hot else []))
	if phase == 0:
		names = (*NAMES, JOB if opened else b"") if loaded else NAMES
		require(b.opens == [(p, 1) for p in names])
		require(b.calls["menu_06"] == int(scan) and b.calls["dialog_screen"] == int(scenario == "blank"))
		require(b.calls["menu_01"] == int(scenario in ("eof", "deleted")))
		require(b.uart[-1].endswith(DONE) == (scenario == "eof"))
	elif phase <= 3:
		require(b.clock.count[TIM4] == 390*phase and not b.uart[-1])
	else:
		require(b.uart[-1] == (HOT if hot else COLD), b.uart[-1])


def exercise(systems, vol, scenario, rows, previous=None):
	boards = []
	for i, (code, entry, firmware) in enumerate(systems):
		if previous:
			image = bytes(previous[i].eeprom)
			blocks = previous[i].disk.blocks
		else:
			image = bytearray(2048)
			if scenario != "blank":
				image[0x474:0x494] = JOB.ljust(32, b"\0")
			blocks = vol.blocks
		b = ResumeBoard(code, entry, image, False, firmware)
		# As in sd_board_resume, registration and the mounted flag are
		# explicit inputs. The recovered functions do the actual scan.
		b.attach_job(vol, 2, dict(blocks))
		b.start(0x5c)
		boards.append(b)
	for phase in range(5):
		for b in boards:
			if 0 < phase < 4:
				ThermalBoard.elapsed(b, ROOM, ROOM)
			elif phase == 4:
				b.send(b"M105\n")
			check(b, scenario, phase)
		compare(boards, (vol.fat, scenario, phase))
		rows.append(f"{vol.fat}\t{scenario}\t{phase}\t{fingerprint(boards[0])}")
	for i, b in enumerate(boards):
		medium(b, previous[i].disk.blocks if previous else vol.blocks, scenario == "eof")
		require(b.eeprom[0x474:0x494] == (b"" if scenario == "blank" else JOB).ljust(32, b"\0"))
		if previous:
			require(b.eeprom == previous[i].eeprom and not b.calls["nv_write"])
	require(not boards[-1].visits["q5_dispatch_g"] and boards[-1].visits["q5_dispatch_m"] == 1)
	return boards


def verify(sections, entries, raw=None, offsets=None, update=False):
	require(not update or raw is not None)
	systems = tuple(models(sections, entries, raw, offsets))
	rows = ["FAT\tScenario\tPhase\tState and events (SHA-256)"]
	for clusters in (1024, 5000, 70000):
		for scenario in ("paused", "blank", "zero", "eof"):
			vol = volume(clusters, NO_MOVE if scenario == "eof" else SCANNED, scenario != "zero")
			boards = exercise(systems, vol, scenario, rows)
			if scenario == "eof":
				exercise(systems, vol, "deleted", rows, boards)
	if update:
		REFERENCE.write_text("\n".join(rows)+"\n", encoding="utf-8", newline="\n")
	else:
		expected = REFERENCE.read_text(encoding="utf-8").splitlines()
		if rows != expected:
			raise AssertionError("Restart trace changed", difference(expected, rows))
	return dict(resets=15, passes=45, checks=len(rows)-1)


def self_test(sections, entries):
	return verify(sections, entries)
