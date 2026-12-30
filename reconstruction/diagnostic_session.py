# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Replay a complete diagnostic session directly from the local review archive."""
from io import BytesIO
import sys
from zipfile import ZipFile

from diagnostic_devices import ADC_REPLY, ROOM
from diagnostic_f103 import OUT, STEM, check, digest, inspect
from diagnostic_package import ARCHIVE, SCREEN, checksum_list
from diagnostic_test import Board, HELLO, OK, REJECT, STATUS


def session(raw, names, lcd, boot):
	board = Board(raw, names, display=lcd)
	log = []

	def exchange(label, line=b"", *, refresh=False):
		board.tick = refresh
		data = board.exchange(line)
		log.append("["+label+"]")
		log.extend("> "+cmd for cmd in line.decode("ascii").splitlines())
		log.extend(data.decode("ascii").splitlines())
		log.append("")
		return data

	check(exchange("power-up") == HELLO+STATUS)
	check(board.panel.png() == boot and not board.card.starts)
	check(exchange("identify", b"M115\nSTATUS\nLCD?\n") == HELLO+OK+STATUS+OK+
		b"LCD ID:%04X 320X240\r\n" % lcd+OK)
	board.sensors.touch.update({0xd0: 1770, 0x90: 2119})
	exchange("touch held", refresh=True)
	board.card.scenario = "hc"
	success = b"SD CHECKING LBA0\r\nSDHC LBA0 OK 55AA\r\nok\r\n"
	check(exchange("read-only probe", b"SD?\n") == success)
	check(board.card.starts == 1 and board.card.words == 128)
	good = board.panel.png()
	check(exchange("readings", b"M105\nTOUCH?\n") == ADC_REPLY+ROOM+b"TOUCH X:1770 Y:2119\r\nok\r\n")
	blocked = b"M104 S200\nM140 S60\nM42 P64 S255\nM42 P61 S0\nM42 P53 S255\nM17\nG28\nM28 TEST\nM500\n"
	check(exchange("attempted control commands", blocked) == REJECT*9)
	check(board.panel.png() == good and board.card.starts == 1)
	board.sensors.failed = len(board.sensors.samples)+5
	board.sensors.stuck = "rx"
	exchange("ADC and SPI timeouts", refresh=True)
	board.card.scenario = "crc"
	check(exchange("card CRC failure", b"SD?\n") == b"SD CHECKING LBA0\r\nSD READ ERROR\r\nok\r\n")
	fault = board.panel.png()
	check(fault != good and board.card.starts == 2)
	check(exchange("check report after errors", b"STATUS\n") == STATUS+OK)
	board.sensors.failed = None
	board.sensors.stuck = ""
	exchange("healthy sensors", refresh=True)
	board.card.scenario = "hc"
	check(exchange("repeat successful read", b"SD?\n") == success)
	check(board.card.starts == 3 and board.panel.png() == good)
	summary = exchange("all results", b"REPORT?\n")
	check(summary.startswith(HELLO+STATUS+b"UPTIME 00:00:00\r\n") and b"TOUCH X:1770 Y:2119" in summary)
	check(summary.endswith(b"LAST SD TEST\r\nSDHC LBA0 OK 55AA\r\nok\r\n") and board.card.starts == 3)
	check(exchange("final status", b"STATUS\n") == STATUS+OK)
	return (good, fault), "\n".join(log)


def main():
	check(len(sys.argv) == 1, "Use only the local review archive")
	blob = (OUT/ARCHIVE).read_bytes()
	check((OUT/(ARCHIVE+".sha256")).read_bytes() == checksum_list({ARCHIVE: blob}), "Archive mismatch")
	with ZipFile(BytesIO(blob)) as archive:
		check(archive.testzip() is None, "Damaged archive")
		raw, names, _ = inspect(archive.read(STEM+".elf"))
		check(raw == archive.read(STEM+".bin"), "Application mismatch")
		boot = archive.read(SCREEN)
	out = OUT/"session"
	out.mkdir(exist_ok=True)
	first = None
	for lcd in (0x9341, 0x8552):
		screens, log = session(raw, names, lcd, boot)
		check(first is None or first == screens, "Panel captures differ")
		first = screens
		header = "OFFLINE MODEL ONLY. No printer connection.\nBinary SHA-256 "+digest(raw)+"\n\n"
		(out/f"simulated-{lcd:04x}.txt").write_text(header+log, encoding="utf-8", newline="\n")
	for label, pixels in zip(("read-only", "timeouts"), first):
		(out/f"simulated-{label}.png").write_bytes(pixels)
	print("PASS packaged diagnostic", digest(raw), "two LCDs, combined faults and recovery", out)


if __name__ == "__main__":
	main()
