# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Exercise the confirmation boundary with the USB1 monitor and the reviewed ARM slot pairs."""
from dataclasses import replace

from controller_package import installed
from diagnostic_f103 import ORIGIN, check
from diagnostic_test import VTOR
from firmware_f103 import images
from two_pass_test import TwoPassBoard
import usb_client as client
from usb_f103 import SLOTS, SIZE
from usb_model import CR
from usb_test import Cable, rejected, target


class MarkerBoard(TwoPassBoard):
	# Capture flash immediately before the only application write, and
	# again when the controller locks after it, before the reply.
	before = after = None

	def store(self, u, access, addr, width, value, context):
		if self.get(VTOR) != ORIGIN:
			check(self.before is None and not self.tx and value == 0x35a5)
			self.before = self.cold_image()
		super().store(u, access, addr, width, value, context)

	def write(self, u, access, addr, width, value, context):
		super().write(u, access, addr, width, value, context)
		if addr == CR and value == 128 and self.before and self.after is None:
			check(not self.tx and not self.busy and self.locked)
			self.after = self.cold_image()


class Interrupted(Cable):
	# Deliver the real staged transfer. Change only what the host sees
	# at confirmation, without modifying flash in the simulated reset.
	def __init__(self, board, names, cause):
		super().__init__(board)
		self.names = names
		self.cause = cause
		self.initial = board
		self.booted = None

	def write(self, data):
		n = super().write(data)
		if data == b"\n" and self.cause == "default" and self.records[-1] == b"Q5RUN\n":
			check(self.pending and self.pending[-1].startswith(b"OQ5/1 APP "))
			self.pending.clear()
		if data == b"\n" and self.cause != "default" and self.records[-1].startswith(b"!K"):
			check(list(self.pending) == [b"OK K\r\n"] and self.board.after)
			self.pending.clear()
			if self.cause == "altered":
				self.pending.append(b"OK X\r\n")
			else:
				self.board = TwoPassBoard(self.initial.after, self.names, 0x8552)
				greeting = self.board.transact()[-1]
				self.booted = client.decode(greeting)
				self.board.protected = SLOTS[self.booted[1].slot]
				if self.cause == "greeting":
					self.pending.append((greeting+"\r\n").encode())
		return n


def interrupted(cause, raw, old, slots, names, active, *, backup=None, seq=14):
	other = "B" if active == "A" else "A"
	base = installed(raw, old, old if backup is None else backup, active, seq)
	prior, destination = target(old, active, seq), target(slots, other, seq+1)
	release = client.identify(destination)
	b = MarkerBoard(base, names, 0x8552)
	b.protected = SLOTS[active]
	check(b.transact() and b.auto() and client.info(b) == ("APP", prior, "OK"))
	wire = Interrupted(b, names, cause)
	link = wire.client()
	check(client.update(link, slots, install=True, release=release) == destination)
	check(client.info(wire.board) == ("APP", destination, "OK"))
	check(sum(line.startswith(b"!K") for line in wire.records) == 1)
	check(wire.records[-4:] == [b"Q5RUN\n", b"Q5?\n", b"M115\n", b"STATUS\n"])
	check(wire.records.count(b"Q5RUN\n") == 1)
	reset = cause in ("lost", "greeting")
	check(wire.records.count(b"Q5ENTER\n") == (1 if reset else 2))
	if reset:
		check(wire.booted == ("BOOT", destination, "OK") and not wire.board.program and not wire.board.erase)
	addr = SLOTS[other]-ORIGIN+28
	check(b.before[addr:addr+2] == b"\xff\xff" and b.after == b.before[:addr]+b"\xa5\x35"+b.before[addr+2:])
	offset = SLOTS[active]-ORIGIN
	check(b.after == b.cold_image() and b.flash_snapshot(active) == base[offset:offset+SIZE])
	for data, selected in ((b.before, prior), (b.after, destination)):
		cold = TwoPassBoard(data, names, 0x8552)
		cold.protected = SLOTS[selected.slot]
		check(client.decode(cold.transact()[-1]) == ("BOOT", selected, "OK"))
		repeat_install = release in ("dev-16", "dev-17") and selected == destination
		if repeat_install:
			# The selector has the confirmation word even when the host never
			# received it. A retry in the monitor must leave DEV-15 intact.
			retry = Cable(cold)
			message = rejected(client.update, retry.client(), slots, install=True, release=release)
			check("requires confirmed DEV-15" in message and retry.records == [b"Q5?\n"])
			check(cold.cold_image() == data and not cold.program and not cold.erase)
		# USB1 extends its idle window to 12 seconds after any received byte.
		rows = cold.auto(12000001) if repeat_install else cold.auto()
		check(rows and client.info(cold) == ("APP", selected, "OK"), rows)
		client.healthy(cold, selected)
		check(not cold.program and not cold.erase)
	print("PASS", release, cause, active, seq, "then", other, seq+1, "one confirmation and both cold defaults", flush=True)


def rejected_replies(slots):
	image = target(slots, "A", 15)
	other = [replace(image, slot="B"), replace(image, sequence=14),
		replace(image, length=image.length-4), replace(image, crc=image.crc ^ 1)]

	class Link:
		def request(self, line):
			self.lines.append(line)
			if line == client.packet("K"+image.fields()):
				if self.response is None:
					raise TimeoutError
				return self.response
			check(line == "Q5?")
			return self.reply

	link = Link()
	count = 0
	for mode in ("APP", "BOOT"):
		for seen in other+[image]:
			for state in ("TRIAL", "OK"):
				if seen == image and state == "OK":
					continue
				for ack in (None, "OK K", "OK X"):
					if ack is None and (mode, seen, state) == ("APP", image, "TRIAL"):
						continue  # Valid retry exercised in usb_test and controller_package.
					link.lines = []
					link.response = ack
					link.reply = (f"OQ5/1 {mode} {seen.slot} {seen.sequence:08X} "
						f"{seen.length:08X} {seen.crc:08X} {state}")
					rejected(client.confirm_trial, link, image)
					check(link.lines == [client.packet("K"+image.fields()), "Q5?"])
					count += 1
	print("PASS", count, "mismatched or unconfirmed states, no repeated confirmation", flush=True)


def missing_start(slots):
	image = target(slots, "A", 15)
	identity = client.RELEASES[client.identify(image)].identity
	row = f"OQ5/1 APP A 0000000F {image.length:08X} {image.crc:08X} OK"

	class Link:
		def request(self, line, *, transition=False):
			self.lines.append(line)
			if line == "Q5RUN":
				check(transition)
				raise TimeoutError
			return self.responses[line]

	# After a missing greeting, an incorrect slot, identity or lock report
	# must stop the host. A correct status alone cannot prove a good start.
	for responses in (
		{"Q5?": row.replace("APP", "BOOT")},
		{"Q5?": row.replace("APP A", "APP B")},
		{"Q5?": row, "M115": client.RELEASES["dev-12"].identity},
		{"Q5?": row, "M115": identity, "STATUS": client.LOCKS.replace("HEAT:LOCKED", "HEAT:ON")},
		{"Q5?": row, "M115": identity, "STATUS": client.LOCKS.replace("MOTION:LOCKED", "MOTION:ON")},
	):
		link = Link()
		link.lines = []
		link.responses = responses
		rejected(client.run_default, link, image)
		check(link.lines == ["Q5RUN", *responses])
	print("PASS missing greeting rejects monitor, wrong slot, wrong identity and either missing lock", flush=True)


def refused_sources(slots, *, release="dev-14", source="dev-12"):
	# A lost final reply can leave either APP or BOOT reporting the new
	# confirmed slot. A repeat install must not erase the recovery image.
	class Link:
		def request(self, line):
			self.lines.append(line)
			check(line == "Q5?")
			return self.reply

	link = Link()
	count = 0
	for installed, build in client.RELEASES.items():
		for slot in ("A", "B"):
			for mode in ("APP", "BOOT"):
				for state in ("OK", "TRIAL"):
					if installed == source and state == "OK":
						continue
					link.lines = []
					link.reply = (f"OQ5/1 {mode} {slot} 0000000F "
						f"{build.length:08X} {build.crcs[slot]:08X} {state}")
					reason = rejected(client.update, link, slots, install=True, release=release)
					expected = f"requires confirmed {source.upper()}" if state == "OK" else "Unconfirmed application"
					check(expected in reason and link.lines == ["Q5?"])
					count += 1
	print("PASS", count, release.upper(), "upgrade refusals after one status query", flush=True)


def unreadable_restart(raw, old, slots, names, active, seq, *, backup=None):
	# DEV-29 reached confirmation, then the PC could not parse Q5? on
	# return to USB1. The original bad line was lost. Inject a short one.
	class ShortReply(Cable):
		def write(self, data):
			n = super().write(data)
			if data == b"\n" and self.board.after and self.records[-2:] == [b"Q5ENTER\n", b"Q5?\n"]:
				check(len(self.pending) == 1 and self.pending[0].startswith(b"OQ5/1 BOOT "))
				self.pending[0] = b"OQ5/1 BOOT ?\r\n"
			return n

	base = installed(raw, old, old if backup is None else backup, active, seq)
	new = target(slots, "A" if active == "B" else "B", seq+1)
	b = MarkerBoard(base, names, 0x8552)
	b.protected = SLOTS[active]
	check(b.transact() and b.auto())
	retained = b.flash_snapshot(active)
	wire = ShortReply(b)
	message = rejected(client.update, wire.client(), slots, install=True, release=client.identify(new))
	check(f"Confirmed {new.slot}{new.sequence}" in message and "OQ5/1 BOOT ?" in message and "Do not reinstall" in message,
		message)
	check(wire.records[-2:] == [b"Q5ENTER\n", b"Q5?\n"] and b"Q5RUN\n" not in wire.records)
	check(sum(line.startswith(b"!K") for line in wire.records) == 1)
	check(b.cold_image() == b.after and b.flash_snapshot(active) == retained)
	check(b.auto(12000001) and client.info(b) == ("APP", new, "OK"))
	client.healthy(b, new)
	print("PASS unreadable status after confirmation, one confirmation, retained slot and automatic restart", flush=True)


def verify(raw, old, slots, names):
	if client.identify(target(slots)) == "dev-14":
		refused_sources(slots)
		unreadable_restart(raw, old, slots, names, "B", 14)
	rejected_replies(slots)
	missing_start(slots)
	for active in ("B", "A"):
		for cause in ("lost", "altered", "greeting", "default"):
			interrupted(cause, raw, old, slots, names, active)


if __name__ == "__main__":
	old = images(True, revision=12)[1]
	for revision in (13, 14):
		raw, slots, names = images(True, revision=revision)
		verify(raw, old, slots, names)
