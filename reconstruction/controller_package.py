# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Reproduce DEV-04 and test the upgrade and recovery without printer access."""
from argparse import ArgumentParser
from io import BytesIO

from controller_test import Controller, IDENTITY, QUEUED, verify
from diagnostic_f103 import ORIGIN, check, digest
from diagnostic_package import archive
from firmware_f103 import CONTROL, images
from firmware_test import LOCKS, ROOM, Native, touch
import usb_client as client
import usb_f103 as usb
from usb_test import Cable, rejected, target

RELEASE = "dev-04"


class Trial(Cable):
	def write(self, data):
		result = super().write(data)
		if data == b"\n" and self.records[-1].startswith(b"!T"):
			b = self.board
			b.expect("M115", IDENTITY, "ok")
			b.expect("STATUS", LOCKS, "ok")
			b.expect("SIM DEMO", "Error:Simulation unavailable")
			b.expect("SIM GRID", "Error:Simulation unavailable")
			b.expect("HEATCFG?", "Error:Settings busy")
			for command in ("M20", "M21", "SD?", "FILES?", "SETTINGS?"):
				b.expect(command, "Error:Trial active")
			for mode in ("LOWER", "NOZZLE", "BED", "TIMER"):
				b.expect("BENCH "+mode, "Error:Command disabled")
			if b.panel.identifier == 0x8552 and not b.sensors.stall:
				touch(b, 223, 222)
				touch(b, 85, 140)
				touch(b, 60, 184)
				b.tick_us(4000000)
			check(not b.card.starts and not b.bus.starts)
		return result


def installed(raw, a, b):
	data = raw[:usb.SLOTS["A"]-ORIGIN]
	for n, name, pair in ((5, "A", a), (4, "B", b)):
		header = usb.header(name, pair[name], n).ljust(usb.PREFIX, b"\xff")
		data += (header+pair[name]).ljust(usb.SIZE, b"\xff")
	return data


def upgrades(raw, slots, names, old, backup):
	ab = installed(raw, old, backup)
	prior, destination = target(old, "A", 5), target(slots, "B", 6)

	def boot(lcd):
		board = Controller(ab, names, lcd)
		board.protected = usb.SLOTS["A"]
		check(board.transact() and board.auto() and client.info(board) == ("APP", prior, "OK"))
		client.healthy(board, prior)
		return board

	b = boot(0x8552)
	cable = Trial(b)
	link = cable.client()
	rejected(client.update, link, slots, install=True, release="dev-03")
	rejected(client.update, link, {**slots, "B": old["B"]}, install=True, release=RELEASE)
	check(not cable.records and b.cold_image() == ab)
	check(client.update(link, slots, release=RELEASE) == prior and b.cold_image() == ab)
	cable.reject_once = {b"!D00000000", b"!K"}
	cable.lose_request = True
	check(client.update(link, slots, install=True, release=RELEASE) == destination)
	check(not cable.reject_once and cable.records.count(b"CHECK?\n") == 2)
	check(b.cold_image()[:usb.SLOTS["B"]-ORIGIN] == ab[:usb.SLOTS["B"]-ORIGIN])
	check(not b.bus.starts and not b.card.starts and b.rx_interrupt())
	b = Controller(b.cold_image(), names).boot("B")
	client.healthy(b, destination)
	b.expect("M105", ROOM)
	b.expect("SIM DEMO", QUEUED, "ok")
	b.expect("SIM CANCEL", "ok")
	b.idle()
	print("PASS DEV-03 A to DEV-04 B, trial restrictions, confirmation retry and cold restart", flush=True)
	previous = b.flash_snapshot("B")
	cable = Cable(b)
	cable.lose_confirmation = True
	check(client.update(cable.client(), slots, install=True, release=RELEASE) == target(slots, "A", 7))
	check(previous == b.flash_snapshot("B") and not cable.lose_confirmation)
	b = Controller(b.cold_image(), names, 0x9341).boot()
	b.expect("M105", ROOM)
	check(client.update(Cable(b).client(), old, install=True, release="dev-03") == target(old, "B", 8))
	b = Native(b.cold_image(), names, 0x8552).boot("B")
	client.healthy(b, target(old, "B", 8))
	print("PASS DEV-04 B to A, missing confirmation reply and return to DEV-03", flush=True)
	for lcd, broken in ((0xffff, False), (0x8552, True)):
		b = boot(lcd)
		if broken:
			b.sensors.stall = 4
		cable = Trial(b)
		message = rejected(client.update, cable.client(), slots, install=True, release=RELEASE)
		check("Previous application restarted" in message, message)
		check(not any(r.startswith(b"!K") for r in cable.records))
		check(b.cold_image()[:usb.SLOTS["B"]-ORIGIN] == ab[:usb.SLOTS["B"]-ORIGIN])
		check(b.flash_snapshot("B")[28:30] == b"\xff\xff" and not b.card.starts)
		check(client.info(b) == ("APP", prior, "OK"))
		b = Native(b.cold_image(), names, 0x8552).boot()
		client.healthy(b, prior)
	print("PASS failed LCD or ADC trial leaves old A selected on recovery and reset", flush=True)


def package(with_previous=False):
	_, old, _ = images(True)
	for name, payload in old.items():
		client.validate(name, payload, "dev-03")
	backup = client.load_bundle(release="dev-02") if with_previous else old
	raw, slots, names = images(True, controller=True)
	for name, payload in slots.items():
		client.validate(name, payload, RELEASE)
	check(images(True, controller=True) == (raw, slots, names), "Different rebuilds")
	verify(raw, slots, names)
	upgrades(raw, slots, names, old, backup)
	check(images(controller=True) == (raw, slots, names), "ELF changed during tests")
	payload = archive({name+".slot": data for name, data in slots.items()})
	check(client.load_bundle(BytesIO(payload), release=RELEASE) == slots)
	path = client.RELEASES[RELEASE].path
	check(path.parent == CONTROL)
	temp = path.with_suffix(".tmp")
	temp.write_bytes(payload)
	check(temp.read_bytes() == payload)
	temp.replace(path)
	check(client.load_bundle(release=RELEASE) == slots)
	print("PASS verified USB pair", path, len(payload), digest(payload), flush=True)


if __name__ == "__main__":
	parser = ArgumentParser(description=__doc__, allow_abbrev=False)
	parser.add_argument("--with-previous", action="store_true", help="Use the local DEV-02 backup in slot B")
	package(parser.parse_args().with_previous)
