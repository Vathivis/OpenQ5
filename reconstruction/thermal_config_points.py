"""Follow the five retained point pairs through the manual menu into the text queue."""
from itertools import product
from struct import pack

from display_leveling import LEVEL, MENU, PAGE, UI, menu_fixture, release
from machine import require
import sd_config_init as c
import sd_loop_queue as q

DEFAULT = ((50, 50), (180, 50), (180, 180), (50, 180), (105, 105))
PROFILE = (*DEFAULT[:4], (150, 150))
DISTINCT = ((-1, 200), (23, -402), (-75, -16), (0, 0), (0x7fffffff, -0x80000000))
SPEEDS = ((1500, 3000), (1800, 1800), (0, 0xffffffff))


def retained(pair, positions, mode, count, geometry, speed):
	pair.reset()
	pair.write(c.MIRROR+c.PROBE, c.MAGIC)
	pair.write(c.MIRROR+c.VERSION, c.CURRENT)
	pair.write(c.MIRROR+0x66c, geometry, 1)
	pair.write(c.MIRROR+0x634, mode, 1)
	pair.write(c.MIRROR+0x638, count, 1)
	values = b"".join(pack("<ii", *xy) for xy in positions)+pack("<II", *speed)
	pair.write(c.MIRROR+0x63c, values)
	pair.write(UI+0xc1, b"\x7e"*51)
	pair.write(UI+0x98, 10, 2)
	pair.call("store_config_defaults")
	m = pair.original
	require(not m.events)
	require(m.cpu.mem_read(UI+0xc1, 3) == bytes([mode, count, 0x7e]))
	require(m.cpu.mem_read(UI+0xc4, len(values)) == values)
	require(m.read(UI+0x220, 1) == geometry)
	pair.write(MENU+0x32, 255, 1)


def expected(point, xy, geometry):
	home = "G28\n" if point == 1 else ""
	raise_z = "G1 Z10\n" if geometry == 3 else "G91\nG1 Z10\nG90\n"
	return (home+raise_z+f"G1 X{xy[0]} Y{xy[1]}\nG1 Z0\n").encode()


def manual(pair, positions, count, geometry, speed, busy):
	retained(pair, positions, 0, count, geometry, speed)
	m = pair.original
	result = []
	visible = min(max(count, 3), 5)
	with menu_fixture(pair):
		pair.call("level_screen")
		ids = [event[-1] for event in m.events if event[0] == "button_create"]
		require(ids == [*range(301, 301+visible), 309] and m.read(PAGE, 1) == 29)
		for index, xy in enumerate(positions[:visible], 1):
			handle = m.read(LEVEL+8+24*index, 2)
			require(handle)
			release(pair, "level_event", handle)
			require(m.read(q.POINT, 1) == index and not m.events)
			q.queue(pair, start=89, busy=busy)
			pair.write(q.HOME, 1, 1)
			pair.call("queue_level_point", q.CONSOLE)
			require(not m.read(q.POINT, 1) and m.read(q.HOME, 1) == int(index != 1))
			line = q.pending(m)
			require(line == (b"!" if busy else expected(index, xy, geometry)), index, line)
			result.append(line)
	return result


def automatic(pair, count):
	retained(pair, PROFILE, 1, count, 3, SPEEDS[1])
	m = pair.original
	with menu_fixture(pair):
		pair.call("level_screen")
		ids = [event[-1] for event in m.events if event[0] == "button_create"]
		require(ids == [301, 302, 303, 304, 301, 302, 303, 309])
		release(pair, "level_event", m.read(LEVEL+8, 2))
		require(m.events[-1] == ("dialog_screen", 17) and not m.read(q.POINT, 1))
		q.queue(pair)
		pair.call("queue_level_point", q.CONSOLE)
		require(not q.pending(m))


def verify(pair):
	for count in (0, 3, 4, 5, 6, 255):
		automatic(pair, count)
	for positions, count, geometry, busy in product((DEFAULT, PROFILE, DISTINCT), (0, 4, 5, 255),
			(0, 3, 4), (False, True)):
		queues = [manual(pair, positions, count, geometry, speed, busy) for speed in SPEEDS]
		require(queues[0] == queues[1] == queues[2])
