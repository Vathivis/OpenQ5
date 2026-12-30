# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise the actual DEV-04 ARM images with synthetic peripherals only."""
from struct import pack_into
import sys

from diagnostic_f103 import check
from diagnostic_test import GPIOB, VTOR
from firmware_f103 import CONTROL, images
from firmware_settings_test import ReadOnlyBus
from firmware_test import LOCKS, ROOM, Native, profile, touch
from native_saved_heat_test import profile as saved_heaters
from usb_f103 import PREFIX, SLOTS

IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-04"
QUEUED = "SIM ONLY QUEUED"
AHB = 0x40021014


class Controller(Native):
	# The normal GPIO guard rejects even a transient heater or driver enable.
	# Only a file selected by touch can leave the SD read clock on between lines.
	streaming = False

	def __init__(self, raw, names, lcd=0x8552):
		super().__init__(raw, names, lcd)
		self.bus = ReadOnlyBus(self)
		e = self.bus.bytes
		pack_into("<hhh", e, 893, 26, 18, 0)
		pack_into("<2f", e, 881, 214.1, 106.9)
		pack_into("<f", e, 153, 218.529)
		pack_into("<3f", e, 800, 0, 0, 18.5)
		e[913:925] = e[933:945] = bytes(12)
		e[1024:1028] = bytes(4)
		saved_heaters(e)

	def write(self, u, access, addr, width, value, context):
		if addr == GPIOB+16 and value & 0xc000c0:
			self.bus.output(value)
		if addr == GPIOB:
			check((value >> 24) & 15 in (4, 6) and value >> 28 in (4, 6))
		super().write(u, access, addr, width, value, context)

	def read(self, u, access, addr, width, value, context):
		if addr == GPIOB+8:
			check(width == 4 and self.get(GPIOB) >> 24 == 0x66)
			self.put(addr, self.bus.read(), width)
			return
		super().read(u, access, addr, width, value, context)

	def check_card_state(self):
		if self.streaming and self.get(AHB) & 0x400:
			# The last CMD17 stays latched until DCTRL is cleared.
			check(self.card.reading and self.card.words == 128)
		else:
			super().check_card_state()

	def boot(self, name="A"):
		self.protected = SLOTS[name]
		check(self.transact() and not self.card.starts)
		rows = self.auto()
		check(self.get(VTOR) == SLOTS[name]+PREFIX and rows[:2] == [IDENTITY, LOCKS], rows)
		check(not self.card.starts and self.locked and not self.bus.starts)
		return self

	def capture(self, name):
		check(not self.panel.remaining and not self.panel.inverted)
		if self.panel.identifier == 0x8552:
			CONTROL.mkdir(parents=True, exist_ok=True)
			(CONTROL/(name+".png")).write_bytes(self.panel.png())

	def idle(self):
		self.streaming = False
		self.check_card_state()
		self.expect("M105", ROOM)
		self.expect("STATUS", LOCKS, "ok")
		check(self.bus.state == "idle" and self.stack_sample() < 8192)
		check(not self.erase and not self.program)

	def summary(self, status=None):
		rows = self.command("SIM?")
		check(len(rows) == 5 and rows[-1] == "ok" and rows[0].startswith("SIM ONLY "), rows)
		if status:
			check(rows[0].endswith(" / "+status), rows)
		return rows


def fixture(b, job=b"G21\nG90\nM25\nM84\n", *, profile_text=b"grid=13\nrim=89"):
	start, _ = profile(b, profile_text)
	sectors = b.card.sectors
	pack_into("<I", sectors[start], 5*32+28, len(job))
	fat = sectors[2048+32+301//128] = bytearray(512)
	pack_into("<I", fat, 301%128*4, 0x0fffffff)
	sector = start+299*8
	check(len(job) <= 8*512)
	for offset in range(0, len(job), 512):
		sectors[sector+offset//512] = bytearray(job[offset:offset+512].ljust(512, b"\x00"))
	return start, sector


def reach(b, state, *, limit=1300):
	for step in range(limit):
		b.tick_us(0)
		if not step%50:
			rows = b.summary()
			actual = int(rows[1].split()[1])
			if actual == state:
				return rows
			check(actual == 1, rows)
	raise AssertionError(("Simulation did not reach state", state, b.summary()))


def demo(raw, names):
	b = Controller(raw, names).boot()
	fixture(b)
	for action in ("TIMER", "LOWER", "NOZZLE", "BED"):
		b.expect("BENCH "+action, "Error:Command disabled")
	for line in ("SIM FILE", "SIM GRID 13", "SIM DEMO X", "SIM G28", "SIM PRINT"):
		b.expect(line, "Error:Command disabled")
	for action in ("PAUSE", "RESUME"):
		b.expect("SIM "+action, "Error:Simulation state")
	b.expect("HEATCFG?", "EEPROM CHECKING", "SAVED ONLY / OUTPUTS LOCKED",
		"TOOL MODE 1 MAX 255 PID X1000 24000 880 80000",
		"BED MODE 0 MAX 255 PID X1000 196000 33020 290000", "ok")
	b.capture("home")
	touch(b, 223, 222)
	b.capture("simulate")
	touch(b, 72, 185)
	b.expect("SIM GRID", "Error:Simulation unavailable")
	b.expect("HEATCFG?", "Error:Settings busy")
	b.expect("M20", "Error:Simulation busy")
	b.expect("SIM PAUSE", "ok")
	paused = b.summary("PAUSED")
	b.tick_us(250000)
	check(b.summary() == paused, "Pause advanced the model")
	b.capture("paused")
	b.expect("M105", ROOM)
	touch(b, 72, 185)
	for _ in range(190):
		b.tick_us(0)
	b.tick_us(250000)
	b.capture("model-temperature")
	b.summary("MODELING HEAT")
	b.expect("M105", ROOM)
	b.expect("STATUS", LOCKS, "ok")
	paused = reach(b, 2)
	check(paused[1] == "STATE 2 COMMANDS 16 TICKS 27565 MS 103981 CONTACTS 0 BYTES 148", paused)
	b.expect("SIM RESUME", "ok")
	completed = reach(b, 3)
	check(completed == ["SIM ONLY DEMO JOB / COMPLETE",
		"STATE 3 COMMANDS 24 TICKS 27935 MS 104544 CONTACTS 0 BYTES 217",
		"SIM STEPS XYZE 18262 18030 17872 459", "FAULT 0 DETAIL 0", "ok"], completed)
	b.tick_us()
	b.capture("complete")
	b.idle()
	check(not b.card.starts)
	print("PASS demo, external and in-file pauses, 24 commands, 27935 events, physical ADC independent", flush=True)


def grid(raw, names):
	b = Controller(raw, names).boot()
	fixture(b)
	touch(b, 225, 222)
	touch(b, 222, 188)
	b.expect("M503", "Q5 grid=13 rim=89 source=Q5.CFG", "ok")
	for _ in range(600):
		b.tick_us(0)
	b.tick_us(250000)
	b.summary("MODELING GRID")
	b.capture("grid-progress")
	touch(b, 73, 185)
	r = b.summary("PAUSED")
	check(r == b.summary())
	touch(b, 73, 185)
	r = reach(b, 3, limit=10800)
	check(r == ["SIM ONLY G33 SURVEY / COMPLETE",
		"STATE 3 COMMANDS 2 TICKS 338120 MS 518969 CONTACTS 169 BYTES 8",
		"SIM STEPS XYZE 275068 268486 223010 0", "FAULT 0 DETAIL 0", "ok"], r)
	b.tick_us()
	b.capture("grid-complete")
	b.idle()
	fixture(b, profile_text=b"grid=17")
	b.expect("SIM GRID", QUEUED, "ok")
	check(b.summary()[1].startswith("STATE 4 COMMANDS 0 TICKS 0 "))
	b.expect("M503", "Q5 grid=0 rim=0 source=UNAVAILABLE", "ok")
	b.idle()
	print("PASS 13 by 13 survey with 89 mm ring, pause, 169 modeled contacts and invalid card profile", flush=True)


def select_job(b):
	touch(b, 85, 140)
	b.capture("media")
	touch(b, 77, 66)
	b.capture("selected")


def open_job(b):
	b.streaming = True
	touch(b, 215, 182)


def file_job(raw, names, *, saved_heat=False):
	from native_program_file_test import example
	b = Controller(raw, names, 0x9341).boot()
	job = example()
	_, sector = fixture(b, job)
	select_job(b)
	open_job(b)
	r = reach(b, 2)
	check(r[0] == "SIM ONLY PLATE000.GCO / PAUSED" and b.get(AHB) & 0x400, r)
	check(b.card.addresses[-3:] == [sector, sector+1, sector+2])
	reads = b.card.starts, list(b.card.addresses)
	b.expect("M21", "Error:Simulation busy")
	b.expect("M105", ROOM)
	check(r == b.summary() and reads == (b.card.starts, b.card.addresses))
	touch(b, 68, 182)
	r = reach(b, 3)
	ticks, ms = (27245, 97644) if saved_heat else (27935, 104544)
	check(r[1] == f"STATE 3 COMMANDS 24 TICKS {ticks} MS {ms} CONTACTS 0 BYTES {len(job)}", r)
	check(r[2] == "SIM STEPS XYZE 18262 18030 17872 459" and r[3] == "FAULT 0 DETAIL 0")
	b.idle()
	b.expect("M20", "Begin file list", "PLATE000.GCO", "End file list", "ok")
	print("PASS touch selection, three FAT32 sectors, M25, resume, EOF and independent rescan", flush=True)


def rejected_files(raw, names):
	for failure in ("rescan", "changed", "fat", "read", "unknown", "cancel", "stop", "monitor"):
		b = Controller(raw, names).boot()
		job = b"G999\n" if failure == "unknown" else b"G21\nG90\nM25\nM84\n"
		start, sector = fixture(b, job)
		select_job(b)
		c = b.card
		if failure == "rescan":
			c.sectors[start][5*32:5*32+11] = b"OTHER   GCO"
			b.expect("M20", "Begin file list", "OTHER.GCO", "End file list", "ok")
			touch(b, 215, 182)
			b.summary("READY")
			check(c.starts == 2 and not b.bus.starts)
			b.idle()
			continue
		if failure == "changed":
			pack_into("<I", c.sectors[start], 5*32+28, len(job)+1)
		elif failure == "fat":
			pack_into("<I", c.sectors[2048+32+301//128], 301%128*4, 301)
		elif failure == "read":
			c.fail_lba = sector
		open_job(b)
		if failure in ("changed", "fat", "read", "unknown"):
			r = reach(b, 4)
			status = {"changed": "FILE CHANGED", "unknown": "UNKNOWN COMMAND"}.get(failure, "FILE ERROR")
			check(r[0].endswith(" / "+status) and r[2] == "SIM STEPS XYZE 0 0 0 0", r)
			if failure in ("changed", "fat"):
				check(sector not in c.addresses)
			b.tick_us()
			b.capture("rejected-"+failure)
			b.idle()
			continue
		reach(b, 2)
		check(b.get(AHB) & 0x400)
		if failure == "cancel":
			touch(b, 216, 186)
			b.summary("CANCELLED")
			b.idle()
		elif failure == "stop":
			b.expect("M112", "Error:Stopped. Outputs locked.")
			b.streaming = False
			b.check_card_state()
			b.expect("SIM DEMO", "Error:Stopped. Reset required.")
			b.expect("STATUS", "STOPPED HEAT:LOCKED MOTION:LOCKED WRITES:OFF", "ok")
		else:
			from diagnostic_f103 import ORIGIN
			r = b.command("Q5ENTER")
			check(b.get(VTOR) == ORIGIN and r[-1].startswith("OQ5/1 BOOT "), r)
			b.streaming = False
			b.check_card_state()
		check(not b.erase and not b.program)
	print("PASS rescan, changed file, cyclic chain, media error, unknown code, cancel, stop and USB entry", flush=True)


def faults(raw, names):
	b = Controller(raw, names).boot()
	b.bus.bytes[104] ^= 1
	b.expect("HEATCFG?", "EEPROM CHECKING", "EEPROM CHECKSUM", "Error:Heater settings unavailable")
	b.expect("SIM DEMO", QUEUED, "ok")
	r = b.summary("EEPROM CHECKSUM")
	check(r[1].startswith("STATE 4 COMMANDS 0 TICKS 0 "))
	b.idle()
	b.bus.bytes[104] ^= 1
	b.expect("SIM DEMO", QUEUED, "ok")
	for _ in range(90):
		b.tick_us(0)
	b.interrupt(b"SIM CANCEL\nM105\nSTATUS\n")
	check(b.transact() == ["ok", ROOM, LOCKS, "ok"])
	r = b.summary("CANCELLED")
	check(r[1].startswith("STATE 5 ") and r[2] != "SIM STEPS XYZE 0 0 0 0")
	b.idle()
	print("PASS bad saved checksum blocks the model, interrupt cancellation and physical status", flush=True)


def verify(raw, slots, names):
	from unittest.mock import patch
	import firmware_test as board
	import firmware_settings_test as settings
	check(set(slots) == {"A", "B"})
	# Reuse the board tests with the identity and ELF directory of this pair.
	with patch.object(board, "IDENTITY", IDENTITY), patch.object(board, "OUT", CONTROL), \
			patch.object(settings, "OUT", CONTROL):
		board.common(raw, names)
	demo(raw, names)
	file_job(raw, names)
	grid(raw, names)
	rejected_files(raw, names)
	faults(raw, names)


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	verify(*images(True, controller=True))
