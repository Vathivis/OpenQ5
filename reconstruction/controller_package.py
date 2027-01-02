# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Reproduce a reviewed controller pair and test the upgrade and recovery without printer access."""
from argparse import ArgumentParser
from io import BytesIO

from controller_test import Controller, QUEUED, verify
from diagnostic_f103 import ORIGIN, check, digest
from diagnostic_package import archive
from firmware_f103 import CLEAN, TARGETS, images
from firmware_test import LOCKS, ROOM, Native, touch
import usb_client as client
import usb_f103 as usb
from usb_test import Cable, rejected, target

FIRST = 4
LATEST = 29

# Active slot and confirmed sequence before the recorded or proposed installation.
INSTALL_START = {4: ("A", 5), 5: ("B", 6), 6: ("A", 7), 7: ("B", 8), 8: ("A", 9),
	9: ("B", 10), 10: ("A", 11), 11: ("B", 12), 12: ("A", 13), 13: ("B", 14),
	14: ("B", 14), 15: ("A", 15), 16: ("B", 16), 17: ("B", 16), 18: ("A", 17), 19: ("B", 18),
	20: ("A", 19), 21: ("B", 20), 22: ("A", 21), 23: ("B", 22), 24: ("A", 23), 25: ("B", 24),
	26: ("A", 25), 27: ("B", 26), 28: ("A", 27), 29: ("B", 28)}


def previous(revision):
	# DEV-14 and DEV-17 start from the confirmed build on the printer.
	return {14: 12, 17: 15}.get(revision, revision-1)


def upgrade_path(revision, clean):
	if clean:
		check(revision == 29)
		return "dev-29c", "dev-29", ("A", 29)
	return f"dev-{revision:02}", f"dev-{previous(revision):02}", INSTALL_START[revision]


class Trial(Cable):
	def __init__(self, board, release):
		super().__init__(board)
		self.release = release
		self.revision = 29 if release == "dev-29c" else int(release.removeprefix("dev-"))
		check(FIRST <= self.revision <= LATEST)

	def write(self, data):
		result = super().write(data)
		if data == b"\n" and self.records[-1].startswith(b"!T"):
			b = self.board
			b.expect("M115", client.RELEASES[self.release].identity, "ok")
			b.expect("STATUS", LOCKS, "ok")
			b.expect("SIM DEMO", "Error:Simulation unavailable")
			b.expect("SIM GRID", "Error:Simulation unavailable")
			if self.revision >= 5:
				b.expect("SIM PROFILE grid=13 rim=89", "Error:Simulation unavailable")
				b.expect("TIMING FAST", "Error:Timing unavailable")
				b.expect("TIMING PATH", "Error:Timing unavailable")
				if self.revision >= 6:
					b.expect("TIMING ARC", "Error:Timing unavailable")
				check(not b.running and not b.enabled)
			b.expect("HEATCFG?", "Error:Settings busy")
			for command in ("M20", "M21", "SD?", "FILES?", "SETTINGS?"):
				b.expect(command, "Error:Trial active")
			for mode in ("LOWER", "NOZZLE", "BED", "TIMER"):
				b.expect("BENCH "+mode, "Error:Command disabled")
			if self.revision >= 18:
				b.expect("SPEEDS?", "Error:Trial active")
			if self.revision >= 8:
				b.expect("BENCH SENSE", "Error:Trial active")
			if self.revision >= 7:
				for mode in ("WATCH", "REFERENCE" if self.revision >= 9 else "DESCEND"):
					b.expect("BENCH "+mode, "Error:Trial active")
			if self.revision >= 9:
				b.expect("BENCH DESCEND", "Error:Command disabled")
				b.expect("SIM MAP ON", "Error:No completed model grid")
			if self.revision >= 15:
				b.expect("BENCH CENTER", "Error:Trial active")
				b.expect("G28", "Error:Command disabled")
				if self.revision >= 16:
					b.expect("BENCH GRID", "Error:Trial active")
				if self.revision >= 22:
					b.expect("BENCH RINGS", "Error:Trial active")
					b.expect("ADC DMA?", "Error:Trial active")
				if self.revision >= 25:
					b.expect("BENCH CHECKBED", "Error:Trial active")
					b.expect("BENCH HOTRINGS", "Error:Trial active")
				if self.revision >= 26:
					b.expect("BENCH FANCHECK", "Error:Trial active")
					b.expect("BENCH HOTEND", "Error:Trial active")
				if self.revision >= 27:
					b.expect("BENCH FEED", "Error:Trial active")
				if self.revision >= 29:
					b.expect("BENCH FEED10", "Error:Trial active")
				if self.release == "dev-29c" or self.revision >= 30:
					b.expect("BENCH CLEAN", "Error:Trial active")
				b.guard.check_idle()
			if b.panel.identifier == 0x8552 and not b.sensors.stall:
				touch(b, 223, 222)
				touch(b, 85, 140)
				touch(b, 60, 184)
				b.tick_us(4000000)
			check(not b.card.starts and not b.bus.starts)
		return result


def installed(raw, old, backup, active, sequence):
	data = raw[:usb.SLOTS["A"]-ORIGIN]
	for name in ("A", "B"):
		n, pair = (sequence, old) if name == active else (sequence-1, backup)
		header = usb.header(name, pair[name], n).ljust(usb.PREFIX, b"\xff")
		data += (header+pair[name]).ljust(usb.SIZE, b"\xff")
	return data


def upgrades(raw, slots, names, old, backup, *, revision=FIRST, clean=False):
	from timing_test import Timed
	from development_test import Development
	from descent_test import Descent
	from sensing_test import Sensing
	from reference_test import ReferenceBoard
	from park_test import ParkBoard
	from full_home_test import FullHomeBoard
	from contact_test import ContactBoard
	from two_pass_test import PrehomeBoard, TwoPassBoard
	models = {3: Native, 4: Controller, 5: Timed, 6: Development, 7: Descent, 8: Sensing, 9: ReferenceBoard,
		10: ParkBoard, 11: FullHomeBoard, 12: ContactBoard, 13: TwoPassBoard, 14: PrehomeBoard}
	if revision >= 15:
		from firmware_f103 import CENTER

		class CenterBoard(PrehomeBoard):
			identity = client.RELEASES["dev-15"].identity
			output = CENTER

		models[15] = CenterBoard
	for grid_revision in range(16, revision+1):
		class GridBoard(PrehomeBoard):
			identity = client.RELEASES[f"dev-{grid_revision:02}"].identity
			output = TARGETS[grid_revision][0]

		models[grid_revision] = GridBoard
	model, previous_model = models[revision], models[previous(revision)]
	release, earlier, (active, seq) = upgrade_path(revision, clean)
	if clean:
		class CleanBoard(PrehomeBoard):
			identity = client.RELEASES["dev-29c"].identity
			output = CLEAN

		model, previous_model = CleanBoard, models[29]
	other = "B" if active == "A" else "A"

	ab = installed(raw, old, backup, active, seq)
	prior, destination = target(old, active, seq), target(slots, other, seq+1)
	if revision == 14:
		check(prior == client.Image("B", 14, 60744, 0xcf8fbc28))
		check(target(backup, other, seq-1) == client.Image("A", 13, 60636, 0xf20bf120))
		check(destination == client.Image("A", 15, 61864, 0x557be844))
		print("PASS initial DEV-11 A13 and DEV-12 B14, target DEV-14 A15", flush=True)
	if revision == 15:
		check(prior == client.Image("A", 15, 61864, 0x557be844))
		check(target(backup, other, seq-1) == client.Image("B", 14, 60744, 0xcf8fbc28))
		check(client.identify(destination) == release)
		print("PASS initial DEV-14 A15 and DEV-12 B14, target DEV-15 B16", flush=True)
	if revision in (16, 17):
		check(prior == client.Image("B", 16, 63268, 0x7186b944))
		check(target(backup, other, seq-1) == client.Image("A", 15, 61864, 0x557be844))
		check(client.identify(destination) == release)
		print(f"PASS initial DEV-15 B16 and DEV-14 A15, target {release.upper()} A17", flush=True)
	if revision == 18:
		check(prior == client.Image("A", 17, 68104, 0xa12c1cbd), "Expected DEV-17 A17 source")
		check(target(backup, other, seq-1) == client.Image("B", 16, 63268, 0x7186b944), "Expected DEV-15 B16 backup")
		check((destination.slot, destination.sequence, client.identify(destination)) == ("B", 18, release), "Expected DEV-18 B18 target")
		print("PASS initial DEV-17 A17 and DEV-15 B16, target DEV-18 B18", flush=True)
	if revision == 19:
		check(prior == client.Image("B", 18, 70404, 0x8cf6e07e), "Expected DEV-18 B18 source")
		check(target(backup, other, seq-1) == client.Image("A", 17, 68104, 0xa12c1cbd), "Expected DEV-17 A17 backup")
		check((destination.slot, destination.sequence, client.identify(destination)) == ("A", 19, release), "Expected DEV-19 A19 target")
		print("PASS initial DEV-18 B18 and DEV-17 A17, target DEV-19 A19", flush=True)
	if revision == 20:
		check(prior == client.Image("A", 19, 70656, 0xb0c7cef7), "Expected DEV-19 A19 source")
		check(target(backup, other, seq-1) == client.Image("B", 18, 70404, 0x8cf6e07e), "Expected DEV-18 B18 backup")
		check((destination.slot, destination.sequence, client.identify(destination)) == ("B", 20, release), "Expected DEV-20 B20 target")
		print("PASS initial DEV-19 A19 and DEV-18 B18, target DEV-20 B20", flush=True)
	if revision == 21:
		check(prior == client.Image("B", 20, 70928, 0x4011e373), "Expected DEV-20 B20 source")
		check(target(backup, other, seq-1) == client.Image("A", 19, 70656, 0xb0c7cef7), "Expected DEV-19 A19 backup")
		check((destination.slot, destination.sequence, client.identify(destination)) == ("A", 21, release), "Expected DEV-21 A21 target")
		print("PASS initial DEV-20 B20 and DEV-19 A19, target DEV-21 A21", flush=True)
	if revision == 22:
		check(prior == client.Image("A", 21, 70928, 0xbdd311ce), "Expected DEV-21 A21 source")
		check(target(backup, other, seq-1) == client.Image("B", 20, 70928, 0x4011e373), "Expected DEV-20 B20 backup")
		check((destination.slot, destination.sequence, client.identify(destination)) == ("B", 22, release), "Expected DEV-22 B22 target")
		print("PASS initial DEV-21 A21 and DEV-20 B20, target DEV-22 B22", flush=True)
	if revision == 23:
		check(prior == client.Image("B", 22, 73600, 0x689a00a8), "Expected DEV-22 B22 source")
		check(target(backup, other, seq-1) == client.Image("A", 21, 70928, 0xbdd311ce), "Expected DEV-21 A21 backup")
		check((destination.slot, destination.sequence, client.identify(destination)) == ("A", 23, release), "Expected DEV-23 A23 target")
		print("PASS initial DEV-22 B22 and DEV-21 A21, target DEV-23 A23", flush=True)
	if revision == 24:
		check(prior == client.Image("A", 23, 73828, 0x2021a007), "Expected DEV-23 A23 source")
		check(target(backup, other, seq-1) == client.Image("B", 22, 73600, 0x689a00a8), "Expected DEV-22 B22 backup")
		check((destination.slot, destination.sequence, client.identify(destination)) == ("B", 24, release), "Expected DEV-24 B24 target")
		print("PASS initial DEV-23 A23 and DEV-22 B22, target DEV-24 B24", flush=True)

	if revision == 25:
		check(prior == client.Image("B", 24, 73824, 0x596f563f), "Expected DEV-24 B24 source")
		check(target(backup, other, seq-1) == client.Image("A", 23, 73828, 0x2021a007), "Expected DEV-23 A23 backup")
		check((destination.slot, destination.sequence, client.identify(destination)) == ("A", 25, release), "Expected DEV-25 A25 target")
		print("PASS initial DEV-24 B24 and DEV-23 A23, target DEV-25 A25", flush=True)

	if revision == 26:
		check(prior == client.Image("A", 25, 76692, 0xb6705a03), "Expected DEV-25 A25 source")
		check(target(backup, other, seq-1) == client.Image("B", 24, 73824, 0x596f563f), "Expected DEV-24 B24 backup")
		check((destination.slot, destination.sequence, client.identify(destination)) == ("B", 26, release), "Expected DEV-26 B26 target")
		print("PASS initial DEV-25 A25 and DEV-24 B24, target DEV-26 B26", flush=True)

	if revision == 27:
		check(prior == client.Image("B", 26, 79676, 0x467b1c21), "Expected DEV-26 B26 source")
		check(target(backup, other, seq-1) == client.Image("A", 25, 76692, 0xb6705a03), "Expected DEV-25 A25 backup")
		check((destination.slot, destination.sequence, client.identify(destination)) == ("A", 27, release), "Expected DEV-27 A27 target")
		print("PASS initial DEV-26 B26 and DEV-25 A25, target DEV-27 A27", flush=True)

	if revision == 28:
		check(prior == client.Image("A", 27, 80864, 0x0bdf0c2d), "Expected DEV-27 A27 source")
		check(target(backup, other, seq-1) == client.Image("B", 26, 79676, 0x467b1c21), "Expected DEV-26 B26 backup")
		check((destination.slot, destination.sequence, client.identify(destination)) == ("B", 28, release), "Expected DEV-28 B28 target")
		print("PASS initial DEV-27 A27 and DEV-26 B26, target DEV-28 B28", flush=True)

	if clean:
		check(prior == client.Image("A", 29, 82672, 0xbed15a2d), "Expected DEV-29 A29 source")
		check(target(backup, other, seq-1) == client.Image("B", 28, 82404, 0xecbd0a75), "Expected DEV-28 B28 backup")
		check((destination.slot, destination.sequence, client.identify(destination)) == ("B", 30, release))
		print("PASS initial DEV-29 A29 and DEV-28 B28, target DEV-29C B30", flush=True)
	elif revision == 29:
		check(prior == client.Image("B", 28, 82404, 0xecbd0a75), "Expected DEV-28 B28 source")
		check(target(backup, other, seq-1) == client.Image("A", 27, 80864, 0x0bdf0c2d), "Expected DEV-27 A27 backup")
		check((destination.slot, destination.sequence, client.identify(destination)) == ("A", 29, release), "Expected DEV-29 A29 target")
		print("PASS initial DEV-28 B28 and DEV-27 A27, target DEV-29 A29", flush=True)

	def preserved(board):
		offset = usb.SLOTS[active]-ORIGIN
		prefix = usb.SLOTS["A"]-ORIGIN
		check(board.flash_snapshot(active) == ab[offset:offset+usb.SIZE])
		check(board.cold_image()[:prefix] == ab[:prefix])

	def boot(lcd):
		board = model(ab, names, lcd)
		board.protected = usb.SLOTS[active]
		check(board.transact() and board.auto() and client.info(board) == ("APP", prior, "OK"))
		client.healthy(board, prior)
		return board

	def refuse_repeat(board):
		cable = Cable(board)
		before = board.cold_image()
		reason = rejected(client.update, cable.client(), slots, install=True, release=release)
		check(f"requires confirmed {earlier.upper()}" in reason and cable.records == [b"Q5?\n"])
		check(not board.erase and not board.program and board.cold_image() == before)

	b = boot(0x8552)
	cable = Trial(b, release)
	link = cable.client()
	rejected(client.update, link, slots, install=True, release=earlier)
	rejected(client.update, link, {**slots, other: old[other]}, install=True, release=release)
	check(not cable.records and b.cold_image() == ab)
	if revision in (9, 21, 22, 23, 24, 25, 26, 27, 28, 29):
		# The previous panel timeout or cancellation left the real application stopped.
		# Check the locked restart before attempting the normal upgrade.
		b.expect("M112", "Error:Stopped. Outputs locked.")
		rejected(client.update, link, slots, install=True, release=release)
		check(not b.erase and not b.program and b.cold_image() == ab)
		client.monitor(link, prior)
		client.run_default(link, prior)
		check(b.cold_image() == ab)
		print(f"PASS stopped {earlier.upper()} refuses install, verified selector restart preserves both slots", flush=True)
	check(client.update(link, slots, release=release) == prior and b.cold_image() == ab)
	if revision >= 15:
		check(not b.erase and not b.program)
	cable.reject_once = {b"!D00000000", b"!K"}
	cable.lose_request = True
	check(client.update(link, slots, install=True, release=release) == destination)
	check(not cable.reject_once and cable.records.count(b"CHECK?\n") == 2)
	preserved(b)
	check(not b.bus.starts and not b.card.starts and b.rx_interrupt())
	b = model(b.cold_image(), names).boot(other)
	client.healthy(b, destination)
	b.expect("M105", ROOM)
	if revision >= 15:
		for command in ("BENCH NOZZLE", "BENCH BED", "G28"):
			b.expect(command, "Error:Command disabled")
	b.expect("SIM DEMO", QUEUED, "ok")
	b.expect("SIM CANCEL", "ok")
	b.idle()
	print(f"PASS {earlier} {active} to {release} {other}, trial restrictions, confirmation retry and cold restart", flush=True)
	if revision >= 14:
		refuse_repeat(b)
		preserved(b)
		print(f"PASS repeated {release.upper()} install stopped before monitor entry, both slots unchanged", flush=True)
		# Exercise the other destination independently. Do not overwrite
		# the recovery slot of the installation just checked.
		b = model(installed(raw, old, backup, other, seq+1), names, 0x8552)
		b.protected = usb.SLOTS[other]
		if revision >= 15:
			check(b.transact() and client.info(b) == ("BOOT", target(old, other, seq+1), "OK"))
		else:
			check(b.transact() and b.auto() and client.info(b) == ("APP", target(old, other, seq+1), "OK"))
	selected = b.flash_snapshot(other)
	cable = Trial(b, release) if revision >= 15 else Cable(b)
	cable.lose_confirmation = True
	check(client.update(cable.client(), slots, install=True, release=release) == target(slots, active, seq+2))
	check(selected == b.flash_snapshot(other) and not cable.lose_confirmation)
	b = model(b.cold_image(), names, 0x9341).boot(active)
	b.expect("M105", ROOM)
	if revision >= 15:
		client.healthy(b, target(slots, active, seq+2))
		refuse_repeat(b)
		check(selected == b.flash_snapshot(other))
		print(f"PASS {earlier} {other} to {release} {active}, lost confirmation reply preserves recovery", flush=True)
	else:
		check(client.update(Cable(b).client(), old, install=True, release=earlier) == target(old, other, seq+3))
		b = previous_model(b.cold_image(), names, 0x8552).boot(other)
		client.healthy(b, target(old, other, seq+3))
		print(f"PASS {release} in {active}, missing confirmation reply and return to {earlier}", flush=True)
	for lcd, broken in ((0xffff, False), (0x8552, True)):
		b = boot(lcd)
		if broken:
			b.sensors.stall = 4
		cable = Trial(b, release)
		message = rejected(client.update, cable.client(), slots, install=True, release=release)
		check("Previous application restarted" in message, message)
		check(not any(r.startswith(b"!K") for r in cable.records))
		preserved(b)
		check(b.flash_snapshot(other)[28:30] == b"\xff\xff" and not b.card.starts)
		check(client.info(b) == ("APP", prior, "OK"))
		b = previous_model(b.cold_image(), names, 0x8552).boot(active)
		client.healthy(b, prior)
	print(f"PASS failed LCD or ADC trial leaves old {active} selected on recovery and reset", flush=True)


def verify_upgrade(raw, slots, names, old, backup, *, revision, clean=False):
	"""Verify USB against linked images independently of the board behavior suite."""
	upgrades(raw, slots, names, old, backup, revision=revision, clean=clean)
	if revision >= 14:
		from usb_confirmation_test import interrupted, refused_sources, unreadable_restart
		release, earlier, (active, seq) = upgrade_path(revision, clean)
		if revision >= 15:
			refused_sources(slots, release=release, source=earlier)
		if clean or revision >= 30:
			unreadable_restart(raw, old, slots, names, active, seq, backup=backup)
		interrupted("greeting", raw, old, slots, names, active, backup=backup, seq=seq)


def package(with_previous=False, *, revision=FIRST):
	if revision >= 18:
		check(f"dev-{revision}" in client.RELEASES, f"DEV-{revision} reviewed slot pins are missing")
	from timing_test import verify as timing_tests
	from development_test import verify as development_tests
	from descent_test import verify as descent_tests
	from sensing_test import verify as sensing_tests
	from reference_test import verify as reference_tests
	from park_test import verify as park_tests
	from full_home_test import verify as full_home_tests
	from contact_test import verify as contact_tests
	from two_pass_test import verify as two_pass_tests, verify_prehome
	tests = {4: verify, 5: timing_tests, 6: development_tests, 7: descent_tests, 8: sensing_tests,
		9: reference_tests, 10: park_tests, 11: full_home_tests, 12: contact_tests, 13: two_pass_tests, 14: verify_prehome}
	if revision == 15:
		from center_board_test import verify as center_tests
		tests[15] = center_tests
	if revision == 16:
		from grid_board_test import verify as grid_tests
		tests[16] = grid_tests
	if revision == 17:
		from grid_board_test import HEIGHTS_10, verify_ten as grid_ten_tests
		from grid_client_test import replay
		from repeat_center_board_test import verify as repeat_center_tests
		from repeat_client_test import replay_center
		tests[17] = grid_ten_tests
	if revision == 18:
		from fast_board_test import verify as fast_tests
		tests[18] = lambda raw, slots, names: fast_tests((raw, slots, names))
	if revision == 19:
		from edge_board_test import verify as edge_tests
		tests[19] = lambda raw, slots, names: edge_tests((raw, slots, names))
	if revision in (20, 21):
		from relaxed_board_test import verify as relaxed_tests
		tests[revision] = lambda raw, slots, names: relaxed_tests((raw, slots, names), revision=revision)
	if revision == 22:
		from rings_board_test import verify as rings_tests
		tests[22] = lambda raw, slots, names: rings_tests((raw, slots, names))
	if revision in (23, 24, 25, 26, 27, 28, 29):
		from clock72_board_test import verify as clock_board_tests
		from clock72_client_test import verify as clock_client_tests
		from clock_profile_test import verify as idle_clock_tests
		clock_client_tests(revision=revision)

		def verify_clocks(raw, slots, names):
			image = (raw, slots, names)
			idle_clock_tests(image, revision)
			clock_board_tests(image, revision=revision)
			if revision >= 24:
				from panel_buttons_test import verify as button_tests
				button_tests(image, revision=revision)
			if revision >= 25:
				from bed_control_test import verify as control_tests
				from bed_client_test import verify as client_tests
				from bed_board_test import verify as heated_tests
				control_tests()
				client_tests()
				heated_tests(image, revision=revision)
			if revision >= 26:
				from hotend_control_test import verify as nozzle_control
				from hotend_client_test import verify as nozzle_client
				from hotend_board_test import verify as nozzle_board
				nozzle_control()
				nozzle_client()
				nozzle_board(image, revision=revision)
			if revision >= 27:
				from feed_control_test import verify as feed_control
				from feed_board_test import verify as feed_board
				feed_control()
				feed_board(image, revision=revision)
			if revision >= 28:
				from warm_start_test import verify as warm_start
				warm_start()
			if revision == 29:
				from long_feed_test import verify as long_feed
				long_feed()

		tests[revision] = verify_clocks
	check(revision in tests)
	backup_revision = {14: 11, 15: 12, 16: 14, 18: 15}.get(revision, previous(revision)-1)
	release, earlier, backup_id = (f"dev-{v:02}" for v in (revision, previous(revision), backup_revision))
	_, old, _ = images(True, revision=previous(revision))
	for name, payload in old.items():
		client.validate(name, payload, earlier)
	if with_previous:
		backup = client.load_bundle(release=backup_id)
	elif revision >= 14:
		_, backup, _ = images(True, revision=backup_revision)
		for name, payload in backup.items():
			client.validate(name, payload, backup_id)
	else:
		backup = old
	raw, slots, names = images(True, revision=revision)
	for name, payload in slots.items():
		client.validate(name, payload, release)
	check(images(True, revision=revision) == (raw, slots, names), "Different rebuilds")
	if revision == 7:
		from descent_test import serial_sampling
		source, _, symbols = images(revision=6)
		serial_sampling(source, symbols, previous=True)
	if revision == 8:
		from sensing_test import single_pair
		source, _, symbols = images(revision=7)
		single_pair(source, symbols)
	board_rows = tests[revision](raw, slots, names)
	if revision == 17:
		center_rows = repeat_center_tests(raw, slots, names)
		replay(board_rows, tuple(HEIGHTS_10))
		replay_center(center_rows)
	verify_upgrade(raw, slots, names, old, backup, revision=revision)
	check(images(revision=revision) == (raw, slots, names), "ELF changed during tests")
	write_pair(slots, release, TARGETS[revision][0])


def write_pair(slots, release, directory):
	payload = archive({name+".slot": data for name, data in slots.items()})
	check(client.load_bundle(BytesIO(payload), release=release) == slots)
	path = client.RELEASES[release].path
	check(path.parent == directory)
	temp = path.with_suffix(".tmp")
	temp.write_bytes(payload)
	check(temp.read_bytes() == payload)
	temp.replace(path)
	check(client.load_bundle(release=release) == slots)
	print("PASS verified USB pair", path, len(payload), digest(payload), flush=True)


def package_clean():
	"""Build the separate stationary cleaning update from the DEV-29 source."""
	from clean_board_test import verify as board
	from clean_client_test import replay, verify as host
	from hotend_client_test import verify as regression
	from hotend_control_test import verify as control
	release = "dev-29c"
	_, old, _ = images(True, revision=29)
	_, backup, _ = images(True, revision=28)
	image = images(True, revision=29, clean=True)
	for pair, tag in ((old, "dev-29"), (backup, "dev-28"), (image[1], release)):
		for name, payload in pair.items():
			client.validate(name, payload, tag)
	check(images(True, revision=29, clean=True) == image, "Different cleaning builds")
	control()
	host()
	regression()
	replay(board(image, directory=CLEAN, release=release), release)
	verify_upgrade(*image, old, backup, revision=29, clean=True)
	check(images(revision=29, clean=True) == image, "Cleaning ELF changed during tests")
	write_pair(image[1], release, CLEAN)


if __name__ == "__main__":
	parser = ArgumentParser(description=__doc__, allow_abbrev=False)
	parser.add_argument("--with-previous", action="store_true", help="Use the exact prior pair in the modeled backup slot")
	which = parser.add_mutually_exclusive_group()
	which.add_argument("--timed", action="store_const", const=5, dest="revision", help="Build and check DEV-05")
	which.add_argument("--revision", type=int, choices=range(FIRST, LATEST+1), help="Select a reviewed pair")
	which.add_argument("--clean", action="store_true", help="Build and check DEV-29C from DEV-29")
	parser.set_defaults(revision=FIRST)
	args = parser.parse_args()
	if args.clean:
		package_clean()
	else:
		package(args.with_previous, revision=args.revision)
