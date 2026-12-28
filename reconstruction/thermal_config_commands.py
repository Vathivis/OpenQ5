"""Follow restored menu flags through actual SPI transfers to queued script text."""
from itertools import product
from types import SimpleNamespace

import display_confirm as confirm
import display_grid_test as grid
from display_leveling import LEVEL, MENU, PAGE, UI, menu_fixture, release
from machine import require
import sd_config_init as c
import sd_loop_queue as q
from sd_spi_setup import transactions
from transfer import DATA, STATUS


def restore(pair, settings=(0, 0, 0), count=0, options=0, toggle=0, auto=0):
	pair.reset()
	pair.write(c.MIRROR+c.PROBE, c.MAGIC)
	pair.write(c.MIRROR+c.VERSION, c.CURRENT)
	for cell, value in ((0x618, count), (0x61c, settings[0]), (0x620, settings[1]),
			(0x624, settings[2]), (0x7c4, options), (0x614, toggle), (0x634, auto)):
		pair.write(c.MIRROR+cell, value, 1)
	pair.call("store_config_defaults")
	m = pair.original
	require(m.cpu.mem_read(UI+0x9a, 4) == bytes([count, *settings]))
	require(m.cpu.mem_read(UI+0xc0, 2) == bytes([options, auto]))
	require(m.read(UI+0x9f, 1) == toggle)
	pair.write(MENU+0x32, 255, 1)


def handle(m, page, index):
	return m.read(grid.WINDOW[page]+4+24*index, 2)


def arm_read(pair, address):
	# Deliberately synthetic command text. Only the text queue is run.
	words = (f"A{address:04X}".encode(), f"B{address:04X}".encode())
	data = (b";".join(words)+b";").ljust(201, b"\0")
	pair.write(q.BUFFER, b"!"*201)
	pair.write(q.CURSOR, 0)
	pair.write(q.PROBE_CURSOR, 0)
	pair.feed(DATA, bytes(4)+data)
	pair.feed(STATUS, [3, 3]*205)
	return data, words


def consume(pair, address, payload, probe=False):
	m = pair.original
	data, words = payload
	frame = b"\x03"+address.to_bytes(3, "big")+b"\xa5"*201
	bus = SimpleNamespace(events=[e for e in m.events if e[0] in ("read", "write")])
	require(transactions(bus) == [frame])
	require(m.cpu.mem_read(q.BUFFER, 201) == data)
	cursor, other = (q.PROBE_CURSOR, q.CURSOR) if probe else (q.CURSOR, q.PROBE_CURSOR)
	require(m.read(cursor) == q.BUFFER and not m.read(other))
	name = "g333_service" if probe else "queue_script"
	q.queue(pair, start=95, busy=True)
	pair.call(name, q.CONSOLE)
	require(q.pending(m) == b"!" and m.read(cursor) == q.BUFFER)
	for i, word in enumerate((*words, None)):
		q.queue(pair, start=95)
		pair.call(name, q.CONSOLE)
		require(q.pending(m) == (word+b"\n" if word else b""))
		require(m.read(cursor) == q.BUFFER+min(i+1, 2)*6 and not m.read(other))


def screen(pair, page):
	pair.call(f"menu_{page:02d}")
	m = pair.original
	require(m.read(PAGE, 1) == page)
	return [e for e in m.events if e[0] == "button_create"]


def press(pair, page, index, address):
	key = handle(pair.original, page, index)
	require(key)
	payload = arm_read(pair, address)
	release(pair, f"menu_{page:02d}_event", key)
	consume(pair, address, payload)


def settings(pair, first, second, third):
	restore(pair, settings=(first, second, third))
	with menu_fixture(pair):
		buttons = screen(pair, 12)
		events = tuple(pair.original.events)
		require(len(buttons) == 5+(first == 1))
		require(bool(handle(pair.original, 12, 5)) == (first == 1))
		if first == 1:
			press(pair, 12, 5, 0x854)
	return events


def menu(pair, page, count, toggle=0):
	if page == 24:
		restore(pair, count=count)
		visible = count if count <= 7 else 0
		fixed, start, address = 1, 0, 4
	else:
		restore(pair, options=count, toggle=toggle)
		stored = min(count, 4) if toggle else count
		visible = stored if stored <= 5 else 0
		fixed, start, address = 3+toggle, 2, 0x9ec
	with menu_fixture(pair):
		buttons = screen(pair, page)
		require(len(buttons) == fixed+visible)
		if page == 27:
			require(pair.original.read(UI+0xc0, 1) == stored)
			require(pair.original.read(c.MIRROR+0x7c4, 1) == count)
		for index in range(visible):
			press(pair, page, start+index, address+204*index)
		for index in range(visible, 7 if page == 24 else 5):
			require(not handle(pair.original, page, start+index))
	return visible


def automatic(pair, slot, accepted):
	restore(pair, auto=1)
	m = pair.original
	with confirm.prompts(pair, {**confirm.SERVICES, **confirm.EXTERNAL}):
		confirm.setup(pair)
		pair.call("level_screen")
		release(pair, "level_event", m.read(LEVEL+slot, 2))
		require(m.read(PAGE, 1) == 21 and m.read(confirm.DIALOG, 1) == 17)
		if accepted:
			payload = arm_read(pair, 0xeb4)
		release(pair, "dialog_event", m.read(confirm.DIALOG+(12 if accepted else 14), 2))
		require(m.events[-1] == ("menu_back",))
		if accepted:
			consume(pair, 0xeb4, payload, probe=True)
		else:
			require(not m.read(q.PROBE_CURSOR) and not m.read(q.CURSOR))
			require(not any(e[0] in ("read", "write") for e in m.events))


def verify(pair):
	for first in (0, 1, 2, 255):
		logs = [settings(pair, first, a, b) for a, b in product((0, 1, 255), repeat=2)]
		require(all(events == logs[0] for events in logs))
	counts = (*range(9), 255)
	require(sum(menu(pair, 24, n) for n in counts) == 28)
	require(sum(menu(pair, 27, n) for n in counts) == 15)
	require(sum(menu(pair, 27, n, 1) for n in counts) == 30)
	for slot, accepted in product((8, 0xf8), (False, True)):
		automatic(pair, slot, accepted)
