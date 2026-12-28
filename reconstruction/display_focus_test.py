"""Check focus propagation, sibling order and descendant callbacks."""
from itertools import product
from struct import unpack

from display_dirty_test import PENDING
from display_events import address
from display_geometry_test import windows
from display_images import callbacks
from display_lifecycle_test import FOCUS
from machine import FLASH, require

RESPONSE = 0x20004500
ANCESTORS = ((), (), (1,), (2, 1), (3, 2, 1), (4, 3, 2, 1), (2, 1), (1,))
DESCENDANTS = ((), (2, 3, 4, 5, 6, 7), (3, 4, 5, 6), (4, 5), (5,), (), (), ())


def receive(m, message, *_):
	code, target, source, data = unpack("<IhhI", m.cpu.mem_read(message, 12))
	payload = unpack("<hh", m.cpu.mem_read(data, 4)) if code == 33 else data
	m.events.append((code, target, source, payload, m.read(FOCUS, 2)))
	if code == 31 and data == 1:
		m.write(message+8, m.read(RESPONSE))
	else:
		m.write(message+8, 77)


def visit(m, handle, context, *_):
	m.events.append(("visit", handle, context))


def focus(pair, receive):
	for old, new, result in product(range(8), range(8), (0, 1, 2, 0x80000000, 0xffffffff)):
		windows(pair, receive)
		pair.write(FOCUS, old, 2)
		pair.write(RESPONSE, result)
		actual = pair.call("window_focus", new, results=1)
		e = pair.original.events
		if not new or old == new:
			require(actual == 1 and not e and pair.original.read(FOCUS, 2) == old)
			continue
		require(actual == result and pair.original.read(FOCUS, 2) == new)
		expected = [(31, old, 0, 0, old)] if old else []
		expected.append((31, new, 0, 1, new))
		if result == 0:
			expected.extend((33, h, 0, (old, new), new) for h in ANCESTORS[new]+ANCESTORS[old])
		require(e == expected)
	# The old focus is still an allocated object but no longer in the global list.
	windows(pair, receive)
	pair.write(address(6)+20, 0, 2)
	pair.write(FOCUS, 7, 2)
	pair.write(RESPONSE, 0)
	require(pair.call("window_focus", 2, results=1) == 0)
	require([e[1] for e in pair.original.events] == [7, 2, 1])
	windows(pair, 0)
	pair.write(FOCUS, 0, 2)
	require(pair.call("window_focus", 4, results=1) == 1)


def visits(pair, callback):
	for handle, context, name in product(range(1, 8), (0, 77, 0xffffffff), ("window_visit_children", "window_for_each_child")):
		windows(pair, 0)
		pair.call(name, handle, callback, context)
		require(pair.original.events == [("visit", h, context) for h in DESCENDANTS[handle]])
		pair.call(name, handle, FLASH+0x5f0b1, context)
		for h in DESCENDANTS[handle]:
			# The transparent sibling passes its dirty area to opaque windows.
			require(bool(pair.original.read(address(h)+28, 2) & 32) == (h != 7))
	for handle, flags, context in product(range(8), (0, 1, 2, 3, 0x22, 0x803), (0, 0xffffffff)):
		windows(pair, 0, flags, flags)
		pair.call("window_invalidate_child", handle, context)


def order(pair):
	for h, flags, sibling in product(range(8), (0, 2, 3, 8, 10, 0x22, 0x803), (0, 2, 3, 8, 10)):
		windows(pair, 0)
		if h:
			pair.write(address(h)+28, flags, 2)
			other = pair.original.read(address(h)+26, 2)
			if other:
				pair.write(address(other)+28, sibling, 2)
		pair.call("window_to_front", h)
		if h in (2, 3):
			parent = 1 if h == 2 else 2
			expected = other if flags & 8 or not sibling & 8 else h
			require(pair.original.read(address(parent)+24, 2) == expected)
	windows(pair, 0)
	pair.call("window_to_front", 2)
	require(pair.original.read(PENDING, 2) == 5)
	require(pair.original.read(address(7)+26, 2) == 2)
	pair.call("window_to_back", 2)
	require(pair.original.read(address(1)+24, 2) == 2)


def verify(pair):
	pair.reset()
	with callbacks(pair, {"receive": receive, "visit": visit}) as methods:
		focus(pair, methods["receive"])
		visits(pair, methods["visit"])
	order(pair)
