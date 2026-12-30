# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Synthetic FAT32 sectors, reconstructed file reader and native job logic."""
from pathlib import Path
from struct import pack, pack_into, unpack

from build import SRC
from machine import SRAM, require
from native_executor_test import Runtime, UNITS, RUN, DONE, HOME, PAUSE, SOURCE, SYNTAX
from native_model import Algorithms

STREAM, VOL, DISK = SRAM+0x4400, SRAM+0x5000, SRAM+0x8000
ERROR, CHAIN, READ, WAIT, END = range(5)


def padded(data, at):
	require(len(data)+2 <= at)
	return data+b";"+b" "*(at-len(data)-2)+b"\n"


def example():
	start = b"; Synthetic Q5 job\r\nG21\nG90\nM83\nT0\nG28 X Y Z\nG92 E0\nM140 S60\nM104 T0 S200\n"
	second = b"M190 S60\nM109 S200\nG1 Z5 F1800\nG4 P300\nM106 P0 S128\nM117 Offline sample\n"
	end = b"G1 X5 Y2 E.3 F900\r\nM25\nG1 X0 Y0 E.7 F1200\nG1 E-.25 F600\nM400\nM107\nG4 S.2\nM104 S0\nM140 S0\nM84"
	return padded(padded(start, 510)+second, 1019)+end


def install(arm, data, clusters, last=0xfffffff, size=None, spc=1, flag=0):
	volume = bytearray(0x234)
	pack_into("<6BH", volume, 0, 3, 1, spc, 1, flag, 0, 201)
	pack_into("<6I", volume, 24, 68002, 600, 0, 32, 2, 632)
	card = bytearray(16+17*512)
	for j, c in enumerate(clusters):
		link = clusters[j+1] if j+1 < len(clusters) else last
		pack_into("<I", card, 16+4*c, link)
		first = 16+512+(c-2)*spc*512
		offset = j*spc*512
		chunk = data[offset:offset+spc*512]
		card[first:first+len(chunk)] = chunk
	arm.set(VOL, bytes(volume))
	arm.set(DISK, bytes(card))
	arm.set(STREAM, b"\xe7"*800)
	return arm.call("stream_open", STREAM, VOL, clusters[0], len(data) if size is None else size)


def disk(arm):
	return unpack("<4I", arm.memory(DISK, 16))


def pump(r):
	return r.arm.call("stream_pump", STREAM, RUN, r.now, limit=6000000)


def successful(a):
	r = Runtime(a)
	raw = example()
	require(install(a, raw, (5, 9, 3)))
	for i in range(3):
		require(pump(r) == CHAIN and r.state()[6] == 0)
	stops = 0
	for _ in range(80):
		result = pump(r)
		require(result != ERROR, r.state())
		if result == WAIT:
			before = a.memory(STREAM, 20)
			require(pump(r) == WAIT and before == a.memory(STREAM, 20))
			r.idle(allow_pause=True)
			if r.state()[0] == PAUSE:
				stops += 1
				require(r.axes[3] == 110)
				for _ in range(50):
					require(r.tick() and pump(r) == WAIT)
				require(r.call("resume", r.now))
		if result == END:
			break
	require(result == END and stops == 1 and r.state()[0] == DONE and r.state()[6] == 24)
	require(r.axes[3] == 275 and r.steps == [18262, 18030, 17872, 459])
	require(r.heat()[6:] == (0,)*4 and not r.state()[7])
	require(disk(a)[2:] == (4, 0) and unpack("<I", a.memory(STREAM, 4))[0] == len(raw))
	print("PASS complete FAT32 program,", len(raw), "bytes, three fragmented clusters, 24 commands, no writes")
	# Two 512-byte sectors per cluster. Split an on/off command at each
	# block boundary and leave off the final newline.
	r = Runtime(a)
	data = padded(b"M106 S250\n", 511)+b"M107\n"
	data = padded(data, 1022)+b"M117 done"
	require(install(a, data, (5, 3), spc=2))
	for _ in range(20):
		if pump(r) == END:
			break
	require(r.state()[0] == DONE and r.state()[6] == 3 and b"done\0" in a.memory(RUN, 2048))
	require(disk(a)[2:] == (4, 0))


def failures(a):
	total = 0
	for kwargs in (dict(size=0), dict(size=0xffffffff), dict(spc=3), dict(spc=0), dict(flag=1)):
		require(not install(a, b"M106", (4,), **kwargs))
		require(not disk(a)[3])
		total += 1
	for clusters, last in (((4,), 0xfffffff), ((4,), 1), ((4,), 0xffffff7), ((4,), 0),
			((4,), 0xfffffff0), ((4,), 100000), ((4, 9), 4), ((4, 9, 3), 9)):
		r = Runtime(a)
		require(install(a, example(), clusters, last=last))
		for _ in range(3):
			if pump(r) == ERROR:
				break
		r.stopped(SOURCE)
		require(not r.state()[6] and not disk(a)[3])
		total += 1
	for addr, value in ((DISK, 1), (DISK+4, 32), (DISK+4, 634), (VOL+6, 202), (VOL+4, 1)):
		r = Runtime(a)
		require(install(a, b"M106 S20", (4,)))
		a.set(addr, pack("<I", value))
		for _ in range(2):
			if pump(r) == ERROR:
				break
		r.stopped(SOURCE)
		require(not r.state()[6] and not disk(a)[3])
		total += 1
	for removed in (True, False):
		r = Runtime(a)
		data = padded(b"M104 S200\n", 510)+b"M140 S60\n"
		require(install(a, data, (5, 9)))
		require(pump(r) == CHAIN and pump(r) == CHAIN and pump(r) == READ)
		require(r.advance(100000) and r.heat()[-2] == 255)
		a.set(DISK if removed else DISK+4, pack("<I", 1 if removed else 639))
		for _ in range(10):
			if pump(r) == ERROR:
				break
		r.stopped(SOURCE)
		require(r.state()[6] == 1 and not disk(a)[3])
		total += 1
	r = Runtime(a)
	require(install(a, b"G28\n", (4,)) and pump(r) == CHAIN and pump(r) == WAIT)
	require(r.state()[0] == HOME)
	a.set(DISK, pack("<I", 1))
	require(pump(r) == ERROR)
	r.stopped(SOURCE)
	total += 1
	r = Runtime(a)
	require(install(a, b"N1 M106\nN1 M106\n", (4,)))
	require(pump(r) == CHAIN and pump(r) == READ and pump(r) == ERROR)
	r.stopped(SYNTAX)
	require(r.state()[6] == 1 and not disk(a)[3])
	print("PASS", total+1, "rejected or interrupted FAT32 jobs, no write requests")


def final_pauses(a):
	for index, op in enumerate((b"M0", b"M1", b"M25", b"M400 U1")):
		for end in (b"", b"\n", b"\r", b"\r\n"):
			r = Runtime(a)
			r.line("G28")
			r.line("M104 S60")
			r.line("M140 S50")
			r.line("M106")
			require(r.advance(100000) and all(r.heat()[6:]))
			# Put the command across either a read block or a cluster.
			data = padded(b"", (127, 511)[index%2])+op+end
			require(install(a, data, (5, 9) if len(data) > 512 else (5,)))
			for _ in range(12):
				rc = pump(r)
				if rc == WAIT:
					break
				require(rc in (CHAIN, READ))
			require(r.state()[0] == PAUSE and r.state()[6] == 5, op, end, r.state())
			require(bool(r.state()[12]) == (not end))
			if end:
				require(r.position()[10] and r.state()[7] and all(r.heat()[6:]))
			else:
				require(not r.position()[10] and not r.state()[7] and r.heat()[6:] == (0,)*4)
			before, reads = a.memory(STREAM, 800), disk(a)
			require(pump(r) == WAIT and before == a.memory(STREAM, 800) and reads == disk(a))
			require(r.call("resume", r.now))
			if end == b"\r\n":
				require(pump(r) == READ)
			require(pump(r) == END and r.state()[0] == DONE and r.state()[6] == 5)
			require(not r.position()[10] and not r.state()[7] and r.heat()[6:] == (0,)*4)
			require(unpack("<I", a.memory(STREAM, 4))[0] == len(data) and not disk(a)[3])
			before = a.memory(STREAM, 800)
			require(not r.call("resume", r.now) and pump(r) == END and before == a.memory(STREAM, 800))

	# A pause requested during the final move must preserve its last
	# event. Resume must finish without a second dispatch or more steps.
	r = Runtime(a)
	for line in ("G28", "M104 S60", "M140 S50", "M106"):
		r.line(line)
	require(r.submit("G1 X1 F300", end=False) and r.call("byte", r.now, -1))
	require(r.tick() and r.call("pause", r.now))
	r.idle(allow_pause=True)
	require(r.state()[0] == PAUSE and r.steps == [872, 855, 781, 0])
	require(not r.position()[10] and not r.state()[7] and r.heat()[6:] == (0,)*4)
	require(r.call("resume", r.now) and r.state()[0] == DONE and r.state()[6] == 5)
	require(not r.call("resume", r.now) and not r.call("tick", r.now, 0, 1000) and not r.state()[4])
	print("PASS 16 final pauses across FAT32 boundaries and final move with one resume, no replay")


def run():
	card = (SRC/"sd_file.c", SRC/"sd_fat.c", Path(__file__).with_name("native_card_fixture.c"))
	arm = Algorithms("program-file", *UNITS, "program_file", extra=card)
	successful(arm)
	failures(arm)
	final_pauses(Algorithms("program-file-pauses", *UNITS, "program_file", extra=card, revision=14))


if __name__ == "__main__":
	run()
