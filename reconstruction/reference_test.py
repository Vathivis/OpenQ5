# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Drive both DEV-09 ARM slots from switch contacts derived from GPIO edges."""
from struct import pack_into
import sys
from unittest.mock import patch

from bench_client import CLEAR, Session, check_reference
import descent_test as descent
import development_test as dev
from diagnostic_f103 import ORIGIN, check
from diagnostic_gpio import A, B, E, RCC, ENABLES, HEATERS, STEPS, Guard
from diagnostic_test import USART
from firmware_bench_test import COUNTER, KEY, RELOAD, WATCHDOG
from firmware_f103 import REFERENCE, images
import firmware_test as board
import sensing_test as sensing
from usb_f103 import PREFIX, SLOTS, header
from usb_test import Cable

IDENTITY = "FIRMWARE_NAME:OpenQ5 F103 DEV-09"
PHASES = ("SEEK", "BACK", "REPEAT", "ALIGN")


class ReferenceBoard(dev.Development):
	def boot(self, name="A"):
		with patch.object(dev, "IDENTITY", IDENTITY), patch.object(dev, "NEXT", REFERENCE):
			return super().boot(name)


class TowerGuard(Guard):
	"""Check every write during the supervised window, including partial masks."""
	def write(self, addr, value):
		b = self.board
		if addr == RCC+0x14 and value == 20:
			check(not b.high)
			b.window = False
		if not b.window:
			return super().write(addr, value)
		check(b.watch == WATCHDOG and b.authorized and b.cleared and not b.reset_pending)
		if addr in (E, B, B+4):
			pin = {E: 2, B: 4, B+4: 9}[addr]
			shift = 4*(pin%8)
			check(value == (b.get(addr) & ~(15 << shift)) | (2 << shift))
			self.check_idle()
			check(not b.enabled and b.get((E if addr == E else B)+12) & 1 << pin)
			b.directions.add((addr, pin))
			return
		if addr not in (E+16, B+16):
			return super().write(addr, value)
		port = addr-16
		direction = 4 if port == E else 528
		if value in (direction, direction << 16):
			check(not b.high and all(map(self.held, STEPS)))
			if port == E:
				check(b.stage == len(b.turns)-1 and len(b.turns) < 4)
				b.turns.append(value == direction)
				check(b.turns[-1] == (len(b.turns)%2 == 1))
			else:
				check(b.stage == len(b.turns)-2 and b.turns[-1] == (value == direction))
				b.stage += 1
			if not b.enabled:
				self.check_idle()
			return
		if (port, value) in ((E, 18 << 16), (B, 256 << 16)):
			check(len(b.directions) == 3 and b.turns == [True] and not b.contacts)
			check(port == (E, B)[len(b.enabled)])
			b.enabled.append((port, value))
			return
		check(len(b.enabled) == 2 and b.stage in range(4))
		check(all(map(self.held, HEATERS+ENABLES[3:]+STEPS[3:])))
		check(all(self.held((p, n, 0)) for p, n, _ in ENABLES[:3]))
		up = b.turns[b.stage]
		check(self.held((E, 2, up)) and self.held((B, 9, up)) and self.held((B, 4, up)))
		bits = 9 if port == E else 32
		index = len(b.edges)%4
		check(port == (E, B, E, B)[index])
		rising = index < 2
		pins = value if rising else value >> 16
		check(not pins & ~bits and value == (pins if rising else pins << 16))
		if not rising:
			check(b.edges[-2] == (port, pins))
		b.edges.append((port, value))
		if not pins:
			check(index%2 == 0 or b.edges[-2][1])
			return
		mask = (((pins >> 3) & 1) | ((pins & 1) << 1)) if port == E else 4
		if rising:
			check(not b.high & mask and not b.broken)
			check(b.heard and b.clock-b.heard < 150000 and b.clock-b.ping <= 200000,
				b.fault, b.clock, b.heard, b.ping)
			check(not b.contacts & 8 and (not up or not b.contacts & mask), b.stage, b.contacts, mask)
			stage = b.pulse_stage()
			if not b.high:
				check(not b.groups or b.clock > b.groups[-1][1])
				b.groups.append([stage, b.clock, 0, len(b.sensors.samples)])
			check(not b.groups[-1][2] & mask and b.groups[-1][1] == b.clock)
			b.groups[-1][2] |= mask
			b.high |= mask
			for i in range(3):
				if mask & (1 << i):
					b.distance[i] += -1 if up else 1
					b.counts[stage][i] += 1
			b.switches()
		else:
			check(b.high & mask == mask)
			b.high ^= mask


class Reference(sensing.Window):
	phases = PHASES
	tests = {"LOWER": "REFERENCE", "TIMER": "WATCH"}
	output = REFERENCE

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.guard = TowerGuard(self)
		self.distance = [56, 48, 30]
		self.counts = [[0]*3 for _ in self.phases]
		self.stage, self.high = -1, 0
		self.groups, self.turns, self.refresh = [], [], []
		self.heard, self.timestamp = 0, False

	def pulse_stage(self):
		return self.stage

	def switches(self):
		# Switches close on upward travel. A small hysteresis on the
		# release is independent of the C code and the modeled clock.
		for i, distance in enumerate(self.distance):
			bit = 1 << i
			threshold = 0
			if i == 0 and self.stage >= 2:
				if self.fault == "early":
					threshold = 21
				if self.fault == "late repeat":
					threshold = -21
			if self.fault == "missing" and i == 2:
				continue
			if distance <= threshold:
				self.contacts |= bit
			elif distance > threshold+3 and not (self.fault == "stuck" and i == 2):
				self.contacts &= ~bit
		if self.fault == "lost contact" and self.stage == 0 and self.distance[1] == 10:
			self.contacts &= ~4
		if self.fault == "recontact" and self.stage == 1 and self.distance[0] == 12:
			self.contacts |= 1

	def time_step(self):
		if self.phase == "run":
			self.clock += 90
		super().time_step()
		if self.fault == "bounce" and self.stage == 0 and self.distance[2] == 0:
			self.contacts &= ~4
		if self.fault == "last probe" and self.stage == 3 and self.counts[3][0] == 185:
			self.contacts |= 8

	def read(self, u, access, addr, width, value, context):
		# Distinguish the host sending a heartbeat from the receiver
		# assigning its timestamp. The UART model can advance between them.
		if addr == USART+4 and self.rx and self.rx[0] == (ord("."), 0):
			self.timestamp = True
		super().read(u, access, addr, width, value, context)
		if addr == COUNTER and self.timestamp:
			self.heard, self.timestamp = self.clock, False
		if self.window and self.directions:
			if self.fault == "input mode" and addr == A+4 and len(self.groups) >= 5:
				self.put(addr, self.get(addr) & ~0xf000, 4)
			if self.fault == "direction up" and addr == B+8:
				self.put(addr, self.get(addr) & ~16, 4)
			if self.fault == "watch changed" and addr == RELOAD and len(self.groups) >= 32:
				self.put(addr, 0, 4)

	def write(self, u, access, addr, width, value, context):
		if addr == KEY and self.watch == WATCHDOG:
			check(width == 4 and value == 0xaaaa and self.window and not self.high and not self.broken)
			check(len(self.groups) == 32*(len(self.refresh)+1))
			check(self.clock-(self.refresh[-1] if self.refresh else self.start_time) < 960000)
			self.refresh.append(self.clock)
			return
		super().write(u, access, addr, width, value, context)


def fixture(raw, names, fault=None, *, timer=False, lcd=0x8552):
	with patch.object(sensing, "Window", Reference), patch.object(sensing, "IDENTITY", IDENTITY):
		return sensing.fixture(raw, names, fault, timer=timer, lcd=lcd)


def slot_b(raw, data):
	# Boot from an independently checked B record, with A left in place.
	return raw.ljust(SLOTS["B"]-ORIGIN, b"\xff")+header("B", data, 2).ljust(PREFIX, b"\xff")+data


def checked(b, reason="OK", *, back_us=15000, full=False):
	rows = b.send(budget=650000000) if full else b.send()
	check(rows[:3] == ["CHECKING LOCKED", "SAMPLING LOCKED", "WAIT PANEL"] and rows[5] == "START", rows)
	check(b.watch == (WATCHDOG[:4] if b.fault == "watchdog" else WATCHDOG))
	check(b.reset_pending and b.cleared and not b.window and not b.high)
	check(not b.heat and not b.erase and not b.program and len(b.edges) == 4*len(b.groups))
	check(b.dry_end-b.dry_start == 5120)
	check(rows[6:-2] == [f"{phase} X:{x} Y:{y} Z:{z}" for phase, (x, y, z) in zip(b.phases, b.counts)], rows)
	check(rows[-2].endswith(" GUARD "+reason), b.fault, rows)
	state = "DONE" if reason == "OK" else "ABORT"
	check(rows[-1] == f"{state} GROUPS {len(b.groups)} LOCKED RESET", b.fault, rows)
	check(b.clock-b.start_time < (120000000 if full else 14000000))
	for (stage, start, _, prior), (after, end, _, current) in zip(b.groups, b.groups[1:]):
		check(current-prior >= 32)
		if stage == after and stage < len(PHASES):
			period = 5000 if not stage else back_us if stage == 1 else 15000
			check(period <= end-start <= period+2000, b.fault, stage, start, end)
	return rows


def host_checks(raw, names, release="dev-09"):
	# The motor fixture models both the I2C bus and the idle pin levels
	# read by BENCH?. Run the real client against its ARM serial replies.
	b = fixture(raw, names)
	session = Session(Cable(b).client(), release=release, report=lambda *args: None)
	session.run("check")
	check(session.reference_profile() == (26, 18, 0) and session.query("M119") == CLEAR)
	check(not b.watch and not b.edges and not b.enabled and not b.heat)
	b.guard.check_idle()
	print("PASS host profile, switches and lock checks against the ARM replies", flush=True)


def success(raw, slots, names):
	b = fixture(raw, names, timer=True)
	check(b.send() == ["CHECKING LOCKED", "DONE TIMER 0 LOCKED RESET"])
	check(b.watch == WATCHDOG and not b.refresh and not b.edges and not b.enabled and not b.heat)
	all_masks = set()
	for slot, distances in (("A", [56, 48, 30]), ("B", [18, 51, 47]), ("A", [47, 18, 51]),
			("A", [640, 632, 614])):
		if slot == "A":
			b = fixture(raw, names)
		else:
			with patch.object(board, "IDENTITY", IDENTITY):
				b = Reference(slot_b(raw, slots[slot]), names, "LOWER", "noise").boot(slot)
			b.put(RCC+0x24, 1 << 29, 4)
			board.profile(b, b"grid=13\nrim=89\n", jobs=0)
			b.sensors.inputs.update({10: 3944, 11: 3936})
			b.dry_clock = 12000000
		for command in ("TIMER", "LOWER", "NOZZLE", "BED", "DESCEND", "REFERENCE 1", "REFERENCE X", "WATCH 1"):
			b.expect("BENCH "+command, "Error:Command disabled")
		for line in ("G28", "G28 X Y Z", "G1 Z12", "M104 S100"):
			b.expect(line, "Error:Command disabled")
		b.distance = distances.copy()
		rows = checked(b)
		check(b.turns == [True, False, True, False])
		check(b.counts == [distances, [160]*3, [160]*3, [186, 178, 160]], b.counts)
		check(b.distance == [186, 178, 160] and not b.contacts)
		n = len(b.groups)
		check(n == max(distances)+506 and len(b.refresh) == n//32)
		check_reference(rows[6:11], rows[11], (26, 18, 0))
		check(b.clock-b.refresh[-1] < 960000)
		check(len(b.sensors.samples)-b.active_start == 32*(n+15))
		check(rows[-2].startswith(f"WINDOWS {n+15} SINGLE {160 if slot == 'B' else 0} "), rows)
		for stage, counts in enumerate(b.counts):
			actual = [mask for phase, _, mask, _ in b.groups if phase == stage]
			want = [sum(1 << i for i in range(3) if step < counts[i]) for step in range(max(counts))]
			check(actual == want, stage, distances)
			all_masks.update(actual)
		print("PASS slot", slot, "contacts", distances, "groups", n, "refreshes", len(b.refresh), flush=True)
	check(all_masks == set(range(1, 8)))
	print("PASS all seven tower masks, two contacts, three releases per pass, saved trims and counter wrap", flush=True)


def blocked(raw, names, *, panel_errors=False):
	cases = (("no link", "CANCELLED"), ("cancel", "CANCELLED"), ("stale", "CANCELLED"),
		("tap", "CANCELLED"), ("timeout", "CANCELLED"), ("profile", "WIRING"), ("sensor", "SENSOR"),
		("update", "CHECK SD BEFORE RESET"), ("pin", "PIN OR DEBUG"), ("no flag", "WATCHDOG CHECK"),
		("reset stuck", "RESET FLAGS"), ("dry time", "SAMPLE TIME"), ("dry link", "SERIAL"),
		("dry switch", "INPUT"), ("dry timeout", "ADC TIMEOUT"), ("dry difference", "ADC DIFFERENCE"))
	for fault, reason in cases:
		if panel_errors and reason == "CANCELLED":
			reason = {"no link": "PANEL LINK", "cancel": "PANEL CANCEL", "stale": "PANEL HELD",
				"tap": "PANEL SHORT HOLD", "timeout": "PANEL TIMEOUT"}[fault]
		b = fixture(raw, names, fault)
		rows = b.send()
		check(rows[-1] == "Error:Bench blocked "+reason, fault, rows)
		check(not b.watch and not b.enabled and not b.heat and not b.groups)
		if reason == "CANCELLED" or reason.startswith("PANEL "):
			check(b.command("STATUS")[0].startswith("STOPPED "))
	for mask in (1, 2, 4, 8):
		b = fixture(raw, names)
		b.contacts = mask
		check(b.send()[-1] == "Error:Bench blocked SWITCH OR PROBE" and not b.watch)
	b = fixture(raw, names, lcd=0x9341)
	check(b.send()[-1] == "Error:Bench blocked BOARD" and not b.watch)
	for fmt, offset, number in (("<h", 893, 41), ("<f", 35, 29.0)):
		b = fixture(raw, names)
		e = b.bus.bytes
		pack_into(fmt, e, offset, number)
		e[104] = 0
		e[104] = sum(e[:1100]) & 255
		rows = b.send()
		check(rows[-1] == "Error:Bench blocked REFERENCE PROFILE" and not b.watch, rows)
	print("PASS", len(cases)+7, "refusals before arming, including saved step offsets and approach rate", flush=True)


def active_stops(raw, names):
	cases = (("watchdog", "WATCHDOG"), ("direction up", "DIRECTION"), ("lost", "LINK"), ("stop", "LINK"),
		("probe", "PROBE"), ("touch", "PANEL"), ("rail", "ADC RAIL"), ("warm", "ADC HOT"),
		("difference", "ADC DIFFERENCE"), ("high", "STEP HIGH"), ("low", "STEP LOW"), ("late", "DEADLINE"),
		("first rail", "ADC RAIL"), ("active timeout", "ADC TIMEOUT"), ("watch changed", "WATCHDOG"),
		("input mode", "INPUT MODE"))
	for fault, reason in cases:
		b = fixture(raw, names, fault)
		checked(b, reason)
		check(b.clock-b.start_time < 300000 and not b.refresh)
		if fault == "lost":
			check(150000 <= b.clock-b.heard <= 151000 and b.clock-b.ping <= 200000)
		if fault in ("watchdog", "direction up"):
			check(not b.enabled)
		expected = {"first rail": 0, "active timeout": 0, "watchdog": 0, "direction up": 0,
			"high": 5, "low": 4, "watch changed": 32, "input mode": 5}
		if fault in expected:
			check(len(b.groups) == expected[fault], fault, b.counts)
	print("PASS", len(cases), "armed stops on the timer, link, touch, probe, ADC and driver pins", flush=True)


def faults(raw, names):
	active_stops(raw, names)
	cases = (("missing", "TOWER SPREAD", 0, [56, 48, 128]), ("stuck", "NO RELEASE", 1, [160]*3),
		("lost contact", "LOST CONTACT", 0, [38, 38, 30]), ("recontact", "RECONTACT", 1, [12]*3),
		("early", "REPEAT ERROR", 2, [139, 141, 141]), ("late repeat", "NO CONTACT", 2, [180, 160, 160]),
		("no switches", "NO CONTACT", 0, [640]*3), ("bounce", "UNSTABLE", 0, [30]*3),
		("last probe", "PROBE", 3, [185, 178, 160]))
	for fault, reason, phase, counts in cases:
		b = fixture(raw, names, fault)
		if fault == "no switches":
			b.distance = [700]*3
		checked(b, reason)
		check(b.stage == phase and b.counts[phase] == counts, fault, b.counts)
	print("PASS", len(cases), "contact faults, 640-step bound, independent stop and release checks", flush=True)


def sd_jobs(raw, names):
	from controller_test import fixture as card, open_job, reach, select_job, touch
	from native_slicer_test import ABSOLUTE, RELATIVE, END, padded

	for before, count, ticks, ms, steps in (
			(ABSOLUTE, 27, 77813, 131410, "37250 52984 55480 15634"),
			(RELATIVE, 20, 83861, 197488, "36798 52532 55512 13946")):
		relative = before == RELATIVE
		job = before+(b"M400 U1\n" if relative else b"")+END
		if relative:
			job = job.replace(b"M84\n", b"M18 S180\n")
		prefix, suffix = job.split(b"G3 ", 1)
		job = padded(prefix, 510)+b"G3 "+suffix
		b = ReferenceBoard(raw, names, 0x8552).boot()
		card(b, job)
		select_job(b)
		open_job(b)
		if relative:
			paused = reach(b, 2, limit=6200)
			check(paused[1] == "STATE 2 COMMANDS 14 TICKS 55836 MS 185238 CONTACTS 0 BYTES 569")
			b.expect("BENCH REFERENCE", "Error:Simulation busy")
			check(paused == b.summary())
			touch(b, 68, 182)
		r = reach(b, 3, limit=6200)
		check(r[1] == f"STATE 3 COMMANDS {count} TICKS {ticks} MS {ms} CONTACTS 0 BYTES {len(job)}", r)
		check(r[2] == "SIM STEPS XYZE "+steps and r[3] == "FAULT 0 DETAIL 0", r)
		moves, fills, events = (5, 3076, 49189) if relative else (7, 3134, 50111)
		b.expect("SIM QUEUE?", f"SIM QUEUE MOVES {moves} FILLS {fills} COMPARES {events} EVENTS {events} DEPTH 0 FAULT 0", "ok")
		b.idle()
		b.closed()
	b = ReferenceBoard(raw, names, 0x8552).boot()
	card(b, ABSOLUTE+END)
	select_job(b)
	reads = b.card.starts
	record = b.bus.bytes
	record[230] = record[104] = 0
	record[104] = sum(record[:1100]) & 255
	open_job(b)
	r = reach(b, 4)
	check(r[0].endswith("EEPROM HEATER PROFILE") and r[1].startswith("STATE 4 COMMANDS 0 TICKS 0 "), r)
	check(b.card.starts == reads and r[2].endswith("0 0 0 0"))
	b.idle()
	print("PASS two sector-split arcs, one pause, two returns to home and invalid saved power cap", flush=True)


def queue_stop(raw, names):
	from controller_test import fixture as card, open_job, reach, select_job
	for ending in ("resume", "cancel", "stop"):
		b = ReferenceBoard(raw, names, 0x8552).boot()
		card(b, b"G28\nM106 S90\nG1 Z216 F1\nG1 Z200 F600\nM84")
		select_job(b)
		open_job(b)
		for step in range(90):
			b.tick_us(0)
			if not step%5:
				fields = b.command("SIM QUEUE?")[0].split()
				if int(fields[11]) > 1:
					break
		check(int(fields[11]) > 1, fields)
		b.expect("SIM PAUSE", "ok")
		r = b.summary("PAUSED")
		q = b.command("SIM QUEUE?")
		b.expect("SIM LINE?", "LINE 3 OFFSET 13 G1", "ok")
		b.tick_us(150000)
		check(r == b.summary() and q == b.command("SIM QUEUE?"))
		if ending == "stop":
			b.expect("M112", "Error:Stopped. Outputs locked.")
			b.expect("SIM RESUME", "Error:Stopped. Reset required.")
			b.expect("STATUS", "STOPPED HEAT:LOCKED MOTION:LOCKED WRITES:OFF", "ok")
			b.streaming = False
			b.check_card_state()
		elif ending == "cancel":
			b.expect("SIM CANCEL", "ok")
			check(b.summary("CANCELLED")[2] == r[2])
			check(b.command("SIM QUEUE?")[0].endswith("DEPTH 0 FAULT 5"))
			b.expect("SIM RESUME", "Error:Simulation state")
			b.idle()
		else:
			b.expect("SIM RESUME", "ok")
			completed = reach(b, 3)
			check(completed[1].startswith("STATE 3 COMMANDS 5 TICKS 2169 "), completed)
			s = b.command("SIM QUEUE?")[0]
			check(s.startswith("SIM QUEUE MOVES 2 ") and s.endswith("COMPARES 4094 EVENTS 1322 DEPTH 0 FAULT 0"), s)
			b.idle()
		b.closed()
		check(not b.erase and not b.program)
	print("PASS frozen step queue, long periods, resume, cancel and M112 during an SD move", flush=True)


def file_grid(raw, slots, names):
	from controller_test import fixture as card, open_job, reach, select_job, touch
	job = (b"G28\nG1 Z20 F3600\nG1 X89\nM25\nM323 S0\nM25\nG1 Z20\nG2 X0 Y-89 I-89\n"
		b"M25\nM323 S1\nG1 Z20\nM25\nG28")
	model = "SIM GRID 13X13 RIM 89 NEXT "
	for slot, lcd in (("A", 0x8552), ("B", 0x9341)):
		record = raw if slot == "A" else slot_b(raw, slots["B"])
		b = ReferenceBoard(record, names, lcd).boot(slot)
		b.expect("SIM MAP?", "SIM GRID NONE", "ok")
		b.expect("SIM MAP ON", "Error:No completed model grid")
		card(b, b"M323 S1")
		select_job(b)
		open_job(b)
		check(reach(b, 4)[0].endswith(" / NO MODEL GRID"))
		b.expect("SIM LINE?", "LINE 1 OFFSET 0 M323", "ok")
		b.idle()
		touch(b, 269, 20)
		card(b, job, profile_text=b"grid=9\n")
		b.expect("SIM PROFILE grid=13 rim=89", "SIM ONLY QUEUED", "ok")
		r = reach(b, 3, limit=10800)
		check(" CONTACTS 169 " in r[1])
		b.expect("SIM MAP?", model+"OFF FILE NONE", "ok")
		b.idle()

		# Preserve the completed grid across a cancelled and a failed survey.
		b.expect("SIM PROFILE grid=5", "SIM ONLY QUEUED", "ok")
		for _ in range(420):
			b.tick_us(0)
		b.expect("SIM CANCEL", "ok")
		b.summary("CANCELLED")
		b.expect("SIM MAP?", model+"OFF FILE NONE", "ok")
		b.idle()
		card(b, profile_text=b"grid=23")
		b.expect("SIM GRID", "SIM ONLY QUEUED", "ok")
		reach(b, 4)
		b.expect("SIM MAP?", model+"OFF FILE NONE", "ok")
		b.idle()
		card(b, job, profile_text=b"grid=9\n")
		select_job(b)
		b.expect("M503", "Q5 grid=9 rim=0 source=Q5.CFG", "ok")
		touch(b, 125, 136)
		b.expect("SIM MAP?", model+"OFF FILE NONE", "ok")
		touch(b, 205, 136)
		b.tick_us(250000)
		b.expect("SIM MAP?", model+"ON FILE NONE", "ok")
		if slot == "A":
			(REFERENCE/"model-grid.png").write_bytes(b.panel.png())
		open_job(b)
		rows = []
		for line, active in ((4, "ON"), (6, "OFF"), (9, "OFF"), (12, "ON")):
			r = reach(b, 2, limit=6400)
			rows.append(tuple(map(int, r[2].split()[3:])))
			check(b.command("SIM LINE?")[0].startswith(f"LINE {line} OFFSET "))
			b.expect("SIM MAP OFF", "Error:Simulation unavailable")
			b.expect("SIM MAP?", model+"ON FILE "+active, "ok")
			check(r == b.summary())
			if slot == "A" and line == 12:
				b.tick_us(250000)
				(REFERENCE/"model-grid-running.png").write_bytes(b.panel.png())
			b.expect("SIM RESUME", "ok")
		# A stationary S0 issues no steps. At (0,-89) the inclined model
		# changes Z by 7120/800 = 8 whole steps for the same absolute Z20.
		check(rows[0] == rows[1] and [a-b for a, b in zip(rows[3], rows[2])] == [8, 8, 8, 0], rows)
		r = reach(b, 3, limit=6400)
		check(r[1].startswith("STATE 3 COMMANDS 13 ") and r[3] == "FAULT 0 DETAIL 0", r)
		b.idle()
		b.expect("SIM MAP OFF", model+"OFF FILE ON", "ok")
		touch(b, 269, 20)
		card(b, b"G28\nM25\nM323 S1 P1")
		select_job(b)
		open_job(b)
		reach(b, 2)
		b.expect("SIM MAP?", model+"OFF FILE OFF", "ok")
		b.expect("SIM RESUME", "ok")
		check(reach(b, 4)[0].endswith(" / BAD PARAMETER"))
		b.idle()
		b.expect("SIM MAP ON", model+"ON FILE OFF", "ok")
		b.expect("SIM PROFILE grid=5", "SIM ONLY QUEUED", "ok")
		reach(b, 3, limit=6400)
		b.expect("SIM MAP?", "SIM GRID 5X5 RIM 0 NEXT OFF FILE NONE", "ok")
		b.idle()
		b.closed()
	print("PASS both slots and displays, 169 contacts, grid selection, two file corrections and grid replacement", flush=True)


def locations(raw, names):
	from controller_test import fixture as card, open_job, reach, select_job, touch
	from native_gcode_test import numbered

	# A physical line is independent of N, comments and 128-byte reads.
	# CR and LF on opposite sides of a FAT sector still end just one line.
	for lcd, edge in ((0x8552, 128), (0x9341, 512)):
		prefix = b";"+b" "*(edge-2)+b"\r\n\n; comment\rG21\n"
		pause = numbered(1, "M25")+b"\r\n"
		end = b"G90\rM107 T0"
		b = ReferenceBoard(raw, names, lcd).boot()
		b.expect("SIM LINE?", "NO SD LINE", "ok")
		card(b, prefix+pause+end)
		select_job(b)
		open_job(b)
		reach(b, 2)
		line = f"LINE 5 OFFSET {len(prefix)} M25"
		prior = b.summary()
		b.expect("SIM LINE?", line, "ok")
		check(prior == b.summary())
		touch(b, 68, 182)
		reach(b, 3)
		b.expect("SIM LINE?", f"LINE 7 OFFSET {len(prefix+pause)+4} M107", "ok")
		b.idle()
		b.expect("SIM DEMO", "SIM ONLY QUEUED", "ok")
		b.expect("SIM LINE?", "NO SD LINE", "ok")
		b.expect("SIM CANCEL", "ok")
		b.idle()

	cases = ((b"; header\r\nG21\n", b"G999", "UNKNOWN COMMAND", " G999"),
		(b"G21\r\n", b"G1 X2\n", "POSITION UNKNOWN", " G1"),
		(b"G28\nM104 S0\n", b"G1 E-1 F320\r\n", "COLD EXTRUSION", " G1"),
		(b"G28\n", b"G1 X190 Y80 Z15", "MOVE LIMIT", " G1"),
		(b"M107\n", b"G1 X2 X4\n", "BAD LINE", ""),
		(b"M107\n", b"N3 G0 X0\n", "BAD LINE", ""),
		(b"G21\n", b"M112", "STOP COMMAND", " M112"))
	for prefix, last, error, code in cases:
		b = ReferenceBoard(raw, names, 0x8552).boot()
		card(b, prefix+last)
		select_job(b)
		open_job(b)
		r = reach(b, 4)
		check(r[0].endswith(" / "+error), last, r)
		b.expect("SIM LINE?", f"LINE {len(prefix.splitlines())+1} OFFSET {len(prefix)}"+code, "ok")
		if error == "COLD EXTRUSION":
			b.tick_us(250000)
			(REFERENCE/"file-error.png").write_bytes(b.panel.png())
		b.idle()
	b = ReferenceBoard(raw, names, 0x8552).boot()
	_, sector = card(b, b"M107\n;"+b" "*508+b"\nM107\n")
	select_job(b)
	b.card.fail_lba = sector+1
	open_job(b)
	r = reach(b, 4)
	check(r[0].endswith(" / FILE ERROR") and r[1].endswith(" BYTES 512"), r)
	b.expect("SIM LINE?", "FILE OFFSET 512", "ok")
	b.idle()
	print("PASS line numbers across CRLF, pause, EOF, seven command errors and one SD error", flush=True)


def verify(raw, slots, names, *, common=True):
	with patch.object(descent, "Descent", ReferenceBoard):
		descent.serial_sampling(raw, names)
		descent.coexistence(raw, names, sensing=True, motion="REFERENCE")
	with patch.object(sensing, "Window", Reference), patch.object(sensing, "IDENTITY", IDENTITY):
		sensing.locked(raw, names)
	host_checks(raw, names)
	success(raw, slots, names)
	blocked(raw, names)
	faults(raw, names)
	sd_jobs(raw, names)
	queue_stop(raw, names)
	file_grid(raw, slots, names)
	locations(raw, names)
	if common:
		with patch.object(dev, "IDENTITY", IDENTITY), patch.object(dev, "NEXT", REFERENCE):
			dev.verify(raw, slots, names, saved_heat=True)


if __name__ == "__main__":
	check(len(sys.argv) == 1)
	verify(*images(True, revision=9))
