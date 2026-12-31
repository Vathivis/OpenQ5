# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Check DEV-18 package gates with fixtures. No board runs or output files."""
from struct import unpack_from
import sys
from types import SimpleNamespace
from unittest.mock import patch
from zlib import crc32

import controller_package as pkg
from diagnostic_f103 import check
from fast_client_test import RELEASE, fake_pair


class ReachedGate(Exception):
	pass


def stopped(action, error, text):
	try:
		action()
	except error as caught:
		check(str(caught) == text, caught)
	else:
		raise AssertionError(f"Expected to stop at {text}")


def installed_fixture():
	check(pkg.INSTALL_START[18] == ("A", 17) and pkg.previous(18) == 17)
	check(pkg.INSTALL_START[17] == ("B", 16) and pkg.previous(17) == 15)
	old = {"A": b"prior A", "B": b"prior B"}
	backup = {"A": b"backup A", "B": b"backup B"}
	prefix = b"monitor".ljust(pkg.usb.SLOTS["A"]-pkg.ORIGIN, b"\xff")
	for active, sequence in (("A", 17), ("B", 18)):
		snapshot = pkg.installed(prefix, old, backup, active, sequence)
		check(snapshot.startswith(prefix) and len(snapshot) == len(prefix)+2*pkg.usb.SIZE)
		for slot, base in pkg.usb.SLOTS.items():
			offset = base-pkg.ORIGIN
			data = old[slot] if slot == active else backup[slot]
			seq = sequence if slot == active else sequence-1
			fields = unpack_from("<7I2H", snapshot, offset)
			check(fields == (0x31553551, seq, base+512, len(data), crc32(data), 0x31513546,
				crc32(snapshot[offset:offset+24]), 0x35a5, 0xffff))
			check(snapshot[offset+32:offset+512] == bytes([255])*480)
			check(snapshot[offset+512:offset+512+len(data)] == data)
	print("PASS initial and opposite-slot synthetic backup layouts and prior revision selection")


def package_gates(fail, *, with_previous=False):
	slots, meta = fake_pair()
	names = {"test": 0}
	candidate = (b"candidate", slots, names)
	old = {"A": b"prior A", "B": b"prior B"}
	backup = {"A": b"backup A", "B": b"backup B"}
	builds = {17: (b"prior", old, {}), 15: (b"backup", backup, {}), 18: candidate}
	seen = []

	def images(rebuild=False, *, revision):
		seen.append(("images", rebuild, revision))
		return builds[revision]

	def validate(slot, data, release):
		seen.append(("pin", release, slot))
		check(data == builds[int(release.split("-")[1])][1][slot])
		if fail == "pin" and release == RELEASE:
			raise ReachedGate("pin")

	def load_bundle(*, release):
		seen.append(("backup", release))
		check(with_previous and release == "dev-15")
		return backup

	def board(image):
		seen.append("board")
		check(image == candidate)
		if fail == "board":
			raise ReachedGate("board")

	def upgrade(raw, pair, symbols, prior, fallback, *, revision):
		seen.append("upgrade")
		check(revision == 18 and (raw, pair, symbols) == candidate and prior == old and fallback == backup)
		if fail == "upgrade":
			raise ReachedGate("upgrade")

	def before_archive(entries):
		seen.append("archive")
		check(entries == {"A.slot": slots["A"], "B.slot": slots["B"]})
		raise ReachedGate("archive")

	fast_board = SimpleNamespace(verify=board)
	with (patch.dict(sys.modules, {"fast_board_test": fast_board}),
			patch.multiple(pkg, images=images, verify_upgrade=upgrade, archive=before_archive),
			patch.multiple(pkg.client, validate=validate, load_bundle=load_bundle),
			patch.dict(pkg.client.RELEASES)):
		pkg.client.RELEASES.pop(RELEASE, None)
		stopped(lambda: pkg.package(revision=18), ValueError, "DEV-18 reviewed slot pins are missing")
		check(not seen, "Unpinned package reached a build or test")
		pkg.client.RELEASES[RELEASE] = meta
		stopped(lambda: pkg.package(with_previous, revision=18), ReachedGate, fail)
	legacy = [("images", True, 17), ("pin", "dev-17", "A"), ("pin", "dev-17", "B")]
	if with_previous:
		legacy.append(("backup", "dev-15"))
	else:
		legacy.extend([("images", True, 15), ("pin", "dev-15", "A"), ("pin", "dev-15", "B")])
	before_pin = [*legacy, ("images", True, 18), ("pin", RELEASE, "A")]
	before_board = [*before_pin, ("pin", RELEASE, "B"), ("images", True, 18), "board"]
	expected = {
		"pin": before_pin,
		"board": before_board,
		"upgrade": [*before_board, "upgrade"],
		"archive": [*before_board, "upgrade", ("images", False, 18), "archive"],
	}
	check(seen == expected[fail], seen)


def verify():
	installed_fixture()
	for gate in ("pin", "board", "upgrade", "archive"):
		package_gates(gate)
	package_gates("archive", with_previous=True)
	print("PASS missing pins, bad pins and failed checks stop before the archive; successful checks reach the output boundary")


if __name__ == "__main__":
	verify()
