# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Rebuild, exercise USB1 recovery and package only the reviewed native slots."""
from io import BytesIO
from argparse import ArgumentParser

from diagnostic_f103 import ORIGIN, check, digest
from diagnostic_package import archive
from firmware_f103 import OUT, images
from firmware_test import Native, ROOM, verify
import usb_client as client
import usb_f103 as usb
from usb_test import Cable, rejected, target

RELEASE = "dev-03"


def previous_pair():
	# Bootstrap files are not needed. Build the two old applications offline
	# in a private folder and compare each against its reviewed USB1 hash.
	original = usb.OUT
	try:
		usb.OUT = OUT/"previous"
		usb.OUT.mkdir(parents=True, exist_ok=True)
		objects = usb.compile_objects("old", usb.COMMON+usb.APP)
		slots = {}
		for name in usb.SLOTS:
			data, _ = usb.unpack_slot(usb.link(name, objects), name)
			client.validate(name, data)
			slots[name] = data
		return slots
	finally:
		usb.OUT = original


def installed(raw, slots):
	data = raw[:usb.SLOTS["A"]-ORIGIN]
	for n, name in enumerate(("A", "B"), 1):
		data += (usb.header(name, slots[name], n).ljust(usb.PREFIX, b"\xff")+slots[name]).ljust(usb.SIZE, b"\xff")
	return data


class TrialCable(Cable):
	def write(self, data):
		result = super().write(data)
		if data == b"\n" and self.records[-1].startswith(b"!T"):
			for mode in ("LOWER", "NOZZLE", "BED", "TIMER"):
				self.board.expect("BENCH "+mode, "CHECKING LOCKED", "Error:Bench blocked INHIBIT")
			check(not self.board.card.starts)
		return result


def upgrades(raw, slots, names, old):
	current, next_image = target(old, "B", 2), target(slots, "A", 3)
	ab = installed(raw, old)
	b = Native(ab, names, 0x8552)
	b.protected = usb.SLOTS["B"]
	check(b.transact() and b.auto() and client.info(b) == ("APP", current, "OK"))
	before = b.cold_image()
	cable = TrialCable(b)
	link = cable.client()
	rejected(client.update, link, slots, install=True)
	rejected(client.update, link, {**slots, "B": old["B"]}, install=True, release=RELEASE)
	check(not cable.records and before == b.cold_image())
	check(client.update(link, slots, release=RELEASE) == current and before == b.cold_image())
	cable.reject_once = {b"!D00000000", b"!K"}
	cable.lose_request = True
	backup = b.flash_snapshot("B")
	check(client.update(link, slots, install=True, release=RELEASE) == next_image)
	check(not cable.reject_once and cable.records.count(b"CHECK?\n") == 2)
	check(b.flash_snapshot("B") == backup and b.cold_image()[:usb.SLOTS["A"]-ORIGIN] == before[:usb.SLOTS["A"]-ORIGIN])
	b.expect("M105", ROOM)
	b = Native(b.cold_image(), names, 0x8552).boot()
	check(client.info(b) == ("APP", next_image, "OK"))
	print("PASS original USB1 B to native A, RAM check, confirmation retry and cold restart", flush=True)
	backup = b.flash_snapshot("A")
	cable = Cable(b)
	cable.lose_confirmation = True
	check(client.update(cable.client(), slots, install=True, release=RELEASE) == target(slots, "B", 4))
	check(b.flash_snapshot("A") == backup and not cable.lose_confirmation)
	b = Native(b.cold_image(), names, 0x9341).boot("B")
	b.expect("M105", ROOM)
	check(client.update(Cable(b).client(), old, install=True) == target(old, "A", 5))
	client.healthy(b)
	print("PASS native A to B, lost acknowledgement and return to USB1", flush=True)
	for lcd, broken in ((0xffff, False), (0x8552, True)):
		b = Native(ab, names, lcd)
		b.protected = usb.SLOTS["B"]
		check(b.transact() and b.auto())
		if broken:
			b.sensors.stall = 4
		cable = Cable(b)
		message = rejected(client.update, cable.client(), slots, install=True, release=RELEASE)
		check("Previous application restarted" in message, message)
		check(client.info(b) == ("APP", current, "OK") and not any(r.startswith(b"!K") for r in cable.records))
		check(b.flash_snapshot("B") == ab[usb.SLOTS["B"]-ORIGIN:])
		check(b.flash_snapshot("A")[28:30] == b"\xff\xff")
		check(not b.card.starts)
	print("PASS failed panel or calibration aborts trial and restarts the previous slot", flush=True)


def previous_install(raw, slots, names):
	# Match this board before the upgrade. Neither earlier ZIP is required
	# for a clean build or for the original USB1 migration tests.
	first = client.load_bundle(release="dev-01")
	prev = client.load_bundle(release="dev-02")
	mixed = raw[:usb.SLOTS["A"]-ORIGIN]
	for n, name, pair in ((3, "A", first), (4, "B", prev)):
		header = usb.header(name, pair[name], n).ljust(usb.PREFIX, b"\xff")
		mixed += (header+pair[name]).ljust(usb.SIZE, b"\xff")
	current = target(prev, "B", 4)
	b = Native(mixed, names, 0x8552)
	b.protected = usb.SLOTS["B"]
	check(b.transact() and b.auto() and client.info(b) == ("APP", current, "OK"))
	client.healthy(b, current)
	backup = b.flash_snapshot("B")
	cable = Cable(b)
	check(client.update(cable.client(), slots, install=True, release=RELEASE) == target(slots, "A", 5))
	check(b.flash_snapshot("B") == backup and b.rx_interrupt() and not b.card.starts)
	b = Native(b.cold_image(), names, 0x8552).boot("A")
	check(b.rx_interrupt())
	b.expect("M105", ROOM)
	check(client.update(Cable(b).client(), prev, install=True, release="dev-02") == target(prev, "B", 6))
	client.healthy(b, target(prev, "B", 6))
	print("PASS DEV-02 B to DEV-03 A, cold start and return to DEV-02", flush=True)


def package(with_previous=False):
	raw, slots, names = images(True)
	for name, payload in slots.items():
		client.validate(name, payload, RELEASE)
	check(images(True) == (raw, slots, names), "Different rebuilds")
	previous = previous_pair()
	verify(raw, slots, names)
	upgrades(raw, slots, names, previous)
	if with_previous:
		previous_install(raw, slots, names)
	check(images() == (raw, slots, names), "ELF changed during tests")
	payload = archive({name+".slot": data for name, data in slots.items()})
	check(client.load_bundle(BytesIO(payload), release=RELEASE) == slots)
	path = client.RELEASES[RELEASE].path
	check(path.parent == OUT)
	temp = path.with_suffix(".tmp")
	temp.write_bytes(payload)
	check(temp.read_bytes() == payload)
	temp.replace(path)
	check(client.load_bundle(release=RELEASE) == slots)
	print("PASS verified USB pair", path, len(payload), digest(payload), flush=True)


if __name__ == "__main__":
	parser = ArgumentParser(description=__doc__, allow_abbrev=False)
	parser.add_argument("--with-previous", action="store_true", help="Also test the local DEV-01 and DEV-02 pairs")
	package(parser.parse_args().with_previous)
