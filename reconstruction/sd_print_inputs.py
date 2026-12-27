"""Check both input modes, sample changes and the timer-driven pause request."""
from itertools import product
from struct import pack

from machine import require
from sd_browser_start import PAGE, UI, mock_calls
from sd_card import reg
from sd_files import FILE
from sd_position import ACTIVE

CLOCKS, STATE, PAUSE = 0x2000cba4, 0x20009a24, 0x20001cd8
PA, SET, CLEAR = 0x40010808, 0x40011010, 0x40011014
TEXT = 0x2000aab4
CALLS = {"menu_clear": 0, "text_background": 1, "text_foreground": 1, "display_clear": 0, "draw_text_at": 3}


def fixture(pair, state=1, mode2=1, mode4=0, option=1, flags=0):
	pair.write(STATE, state, 1)
	pair.write(FILE+ACTIVE, 1, 1)
	pair.write(CLOCKS, bytes(64))
	pair.write(CLOCKS+2, bytes([flags])*7)
	pair.write(UI+0x1e0, bytes([0, mode2, mode4]))
	pair.write(UI+0x93, option, 1)
	pair.write(PAGE, 5, 1)
	pair.write(PAUSE, 0, 1)
	return pair.original


def counter(pair, index, value):
	pair.write(CLOCKS+16+4*index, value)


def sample(pair, *values):
	pair.feed(PA, values)
	pair.call("poll_print_inputs")
	m = pair.original
	if m.read(PAUSE, 1):
		require(("write", SET, 4, 0x20) in m.events and m.read(CLOCKS+1, 1) == 1 and not m.read(CLOCKS+20))
	if not m.read(FILE+ACTIVE, 1):
		require(m.read(PAGE, 1) == 1 and not m.read(PAUSE, 1))
		require([e for e in m.events if e[0] in CALLS] == [("menu_clear",), ("text_background", 0x102030),
			("text_foreground", 0xabcdef), ("display_clear",), ("draw_text_at", 0x20004400, 80, 120)])


def levels(pair):
	for state, option, age, first, second in product((0, 1, 2, 3), (0, 1, 2),
			(0, 999, 1000, 1001, 0xffffffff), (0, 4), (0, 4)):
		m = fixture(pair, state=state, option=option, flags=1)
		counter(pair, 2, age)
		if state != 1:
			sample(pair)
			continue
		if first or age < 1000:
			sample(pair, first, 16)
			require(m.read(CLOCKS+2, 1) == int(not first) and not m.read(PAUSE, 1))
		else:
			sample(pair, first, second)
			pause = not second and option == 1
			require(m.read(PAUSE, 1) == int(pause) and m.read(STATE, 1) == (1 if pause else 3))
			require(m.read(FILE+ACTIVE, 1) == int(pause))
	for age, first, second in product((0, 999, 1000, 1001, 0xffffffff), (0, 16), (0, 16)):
		m = fixture(pair, flags=1)
		counter(pair, 5, age)
		if first or age < 1000:
			sample(pair, 4, first)
			require(m.read(CLOCKS+0x24) == age)
		else:
			sample(pair, 4, first, second)
			require(m.read(PAUSE, 1) == int(not second))
			require(m.read(CLOCKS+5, 1) == int(bool(second)))


def transitions(pair):
	for first, second, final, age, wait, previous, mode in product((0, 4), (0, 4), (0, 4),
			(79, 80, 81), (79, 80, 81), (0, 1, 2), (0, 1, 2)):
		m = fixture(pair, state=mode, mode2=0, flags=previous)
		counter(pair, 3, age)
		counter(pair, 4, wait)
		values = [first]
		if age >= 80:
			values.append(second)
		test = (previous == 1 or age >= 80 and second) and wait >= 80
		if test:
			values.append(final)
		trigger = bool(test and final)
		if mode == 1 and not trigger:
			values.append(16)
		sample(pair, *values)
		require(m.read(PAUSE, 1) == m.read(UI+0x1e0, 1) == int(trigger and mode == 1))
		require(m.read(FILE+ACTIVE, 1) == int(not trigger or mode == 1))
	for first, second, final, age, wait, previous in product((0, 16), (0, 16), (0, 16),
			(1999, 2000, 2001), (1999, 2000, 2001), (0, 1, 2)):
		m = fixture(pair, mode4=1, flags=previous)
		counter(pair, 6, age)
		counter(pair, 7, wait)
		values = [4, first]
		if age >= 2000:
			values.append(second)
		test = (previous == 1 or age >= 2000 and second) and wait >= 2000
		if test:
			values.append(final)
		sample(pair, *values)
		require(m.read(PAUSE, 1) == int(bool(test and final)))


def timed(pair):
	# A short low sample arms the first 80 ms timer. A rising edge arms
	# the second. SysTick also clears the one-second pulse on PC5.
	m = fixture(pair, mode2=0)
	reg(pair, PA, 16)
	pair.call("poll_print_inputs")
	require(m.read(CLOCKS+3, 1) == 1)
	for i in range(80):
		pair.call("systick_irq")
	sample(pair, 20, 20, 20)
	require(m.read(CLOCKS+4, 1) == 1)
	for i in range(80):
		pair.call("systick_irq")
	sample(pair, 20, 20)
	require(m.read(PAUSE, 1) == 1)
	for i in range(1000):
		pair.call("systick_irq")
		require(m.read(CLOCKS+1, 1) == int(i < 999))
	require(m.events[-1] == ("write", CLEAR, 4, 0x20))


def verify(pair):
	pair.reset()
	pair.write(UI+4, pack("<II", 0x102030, 0xabcdef))
	pair.write(TEXT, 0x20004400)
	with pair.intercept(*CALLS):
		mock_calls(pair, CALLS, {})
		hooks = [(m, m.trace_writes(CLOCKS, 64)) for m in pair.machines]
		try:
			levels(pair)
			transitions(pair)
		finally:
			for m, h in hooks:
				m.cpu.hook_del(h)
		timed(pair)
