# /// script
# requires-python = ">=3.15"
# dependencies = ["capstone==5.0.6", "pyelftools==0.32", "unicorn==2.1.4", "ziglang==0.14.1"]
# ///
"""Generate and acknowledge four-axis motion events without any device I/O."""
from math import ceil
from struct import pack, unpack

from machine import SRAM, require
from native_delta_test import setup, DELTA, POS, MACHINE
from native_gcode_test import READER, PENDING, COMMAND
from native_model import Algorithms
from native_path_test import reference
from native_travel_test import STATE, TRAVEL, LINE, COLD

FEED = SRAM+0x2300
START = (0, 0, 800)


def schedule(d, b, e, rate):
	path = list(reference(d, START, b, rate, 300, 0)) if START != b else [(0, 0, 0, 0)]*ceil(abs(e)/367)
	n = len(path)
	for i, (x, y, z, dt) in enumerate(path):
		amount = ((i+1)*abs(e)+n//2)//n - (i*abs(e)+n//2)//n
		if b == START:
			dt = amount*ceil(60000000/(rate*367))
		span = max(dt, amount*200)
		moves = x, y, z, (-amount if e < 0 else amount)
		count = max(1, *map(abs, moves))
		for k in range(count):
			def position(axis, j):
				return (j*abs(moves[axis])+count//2)//count
			mask = sum(1 << a for a in range(4) if position(a, k+1) != position(a, k))
			up = sum(1 << a for a, distance in enumerate((x, y, z, e)) if distance > 0)
			yield ((k+1)*span//count-k*span//count, mask, up)


def run():
	arm = Algorithms("feed", "feed", "travel", "path", "delta", "survey", "gcode")
	d = setup(arm)
	total = events = 0

	def plan(code, warm=1, want=LINE):
		nonlocal total
		total += 1
		arm.set(POS, pack("<3i", *START))
		require(arm.call("locate", STATE, DELTA, MACHINE, POS))
		for byte in code.encode():
			require(arm.call("read_code", READER, byte) == PENDING)
		require(arm.call("read_code", READER, 10) == COMMAND)
		require(arm.call("travel", TRAVEL, STATE, READER, DELTA, 0, warm, limit=5000000) == want)
		return arm.call("feed_begin", FEED, TRAVEL)

	def move(code, b, e, rate, *, abort=-1, cause=0, cold=False):
		nonlocal events
		require(plan(code), code)
		original = arm.memory(STATE, 44)
		expected = arm.memory(TRAVEL, 44)
		require(not arm.call("commit_travel", STATE, TRAVEL))
		count = 0
		for row in schedule(d, b, e, rate):
			stop = count == abort
			rc = arm.call("feed_next", FEED, STATE, cause if stop else 0, int(not e or not (stop and cold)))
			got = unpack("<3I", arm.memory(FEED, 12))
			if stop:
				require(rc == 0xffffffff and got == (0, 0, 0))
				require(not arm.call("commit_travel", STATE, TRAVEL))
				require(arm.memory(STATE, 40) == original[:40] and not arm.memory(STATE+40, 1)[0])
				return
			require(rc == 1 and got == row and row[0] >= 200, code, count, got, row)
			require(arm.memory(STATE, 44) == original, "Premature position change")
			count += 1
			events += 1
		require(abort == -1 and count)
		require(not arm.call("commit_travel", STATE, TRAVEL))
		require(not arm.call("feed_next", FEED, STATE, 0, 1))
		require(arm.memory(STATE, 44) == expected)
		require(not arm.call("commit_travel", STATE, TRAVEL))
		require(arm.memory(FEED, 12) == bytes(12))

	move("G1 X18 Y-5 Z9 E1.04 F1800", (1440, -400, 720), 381, 1800)
	move("G1 X.1 E2 F600", (8, 0, 800), 734, 600)
	move("G1 E-3.1 F2400", START, -1137, 2400)
	move("G1 E2.37 F1", START, 869, 1)
	move("G1 Z10.0125 E.003 F1", (0, 0, 801), 1, 1)
	move("G0 X-9.5 Y5 Z12 F12000", (-760, 400, 960), 0, 12000)
	move("G1 X7 Y4.25 E-.01 F300", (560, 340, 800), -3, 300)
	for bit in (1, 2, 4, 8, 16):
		move("G1 E1 F600", START, 367, 600, abort=37, cause=bit)
	for tick in (0, 137, 366):
		move("G1 E-1 F1200", START, -367, 1200, abort=tick, cold=True)
	require(not plan("G1 E1", 0, COLD))
	require(not plan("G1 X.0125 E2000"))
	require(not arm.call("commit_travel", STATE, TRAVEL))
	# Even the last delivered event needs acknowledgment. A stop there
	# loses the reference and cannot claim that the move completed.
	require(plan("G1 E.003"))
	require(arm.call("feed_next", FEED, STATE, 0, 1) == 1)
	require(arm.call("feed_next", FEED, STATE, 16, 1) == 0xffffffff)
	require(not arm.memory(STATE+40, 1)[0] and not arm.call("commit_travel", STATE, TRAVEL))
	print("PASS native ARM four-axis scheduling,", total, "lines and", events, "checked events")


if __name__ == "__main__":
	run()
