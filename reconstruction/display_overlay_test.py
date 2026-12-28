"""Check cursor callbacks and clipping on a transparent child and an overlapping sibling."""
from itertools import product
from struct import pack, unpack

from display_dirty_test import B, DESKTOP
from display_events import ROOT, item, address
from display_images import callbacks
from display_lifecycle_test import TRANS
from display_paint_test import JOB
from display_shapes import CLIP, DRAW
from display_visible_test import BASE, CURRENT, ENABLE, GUI, LOCAL, NESTING, OVERLAY, PAINT, REGION, pixels, rect
from machine import require

HIDDEN = GUI+27
COVER = (5, 4, 9, 7)


def scene(pair, cb, mode=0, local=0):
	pair.write(GUI, bytes(32))
	pair.write(ROOT, 1, 2)
	pair.write(DESKTOP, 1, 2)
	pair.write(TRANS, 3)
	pair.write(ENABLE, 1, 1)
	pair.write(CURRENT, 2, 2)
	pair.write(LOCAL, local)
	pair.write(B, rect(BASE))
	pair.write(OVERLAY, 0, 2)
	pair.write(0x2000ce50, cb["hide"])
	pair.write(0x2000ce54, cb["show"])
	# Window 2 has a transparent child. Above 2 is a transparent sibling
	# with its own child. An opaque rectangle splits each paint into four.
	item(pair, 1, BASE, cb["paint"], 2, child=2)
	item(pair, 2, BASE, cb["paint"], 3, 1, 4, 3, 2 | mode)
	item(pair, 3, BASE, cb["paint"], 4, 1, 5, 6, 3 | mode)
	item(pair, 4, BASE, cb["paint"], 5, 2, flags=3 | mode)
	item(pair, 5, BASE, cb["paint"], 6, 3, flags=3 | mode)
	item(pair, 6, COVER, 0, 0, 1)
	for h in range(1, 7):
		pair.write(address(h)+8, rect(BASE if h != 6 else COVER))
	pair.write(JOB, pack("<h2xII", 2, address(2), address(2)+8))


def area(m, p):
	return unpack("<4h", m.cpu.mem_read(p, 8))


def exercise(pair):
	def hide(m, p, *_):
		m.events.append(("hide", area(m, p), area(m, CLIP), m.read(OVERLAY, 2)))
		m.write(ENABLE, 1, 1)
		return hide_result

	def show(m, *_):
		m.events.append(("show", m.read(HIDDEN, 1)))
		if suspend == m.read(OVERLAY, 2):
			m.write(ENABLE, 0, 1)

	def paint(m, ptr, *_):
		require(m.read(ptr) == 15)
		m.events.append(("paint", m.read(ptr+4, 2), area(m, CLIP), m.read(OVERLAY, 2),
			m.read(HIDDEN, 1), m.read(DRAW+64, 8)))
		if local:
			m.write(LOCAL, B)
		if clear_overlay:
			m.write(OVERLAY, 0, 2)

	pair.reset()
	clear_overlay = False
	with callbacks(pair, dict(hide=hide, show=show, paint=paint)) as cb:
		for mode, local, hide_result, suspend in product((0, 0x1000), (0, B), (0, 1), (None, 0, 3, 4, 5)):
			for name, arg in (("paint_window", JOB), ("paint_children", address(2))):
				scene(pair, cb, mode, local)
				pair.call(name, arg, limit=500000)
				m = pair.original
				require(m.read(NESTING) == 0 and not m.read(PAINT, 1) and not m.read(OVERLAY, 2))
				rows = [e for e in m.events if e[0] == "paint"]
				handles = [2, 4, 3, 5] if name == "paint_window" else [4]
				if mode:
					require([e[1] for e in rows] == handles)
					require(len(rows) == len(m.events))
				else:
					require({e[1] for e in rows} == set(handles))
					hides = sum(e[0] == "hide" for e in m.events)
					require(m.events.count(("show", 0)) == hides*hide_result)
					if suspend is None:
						require(hides == len(rows))
						for handle in handles:
							covered = set()
							for e in rows:
								if e[1] != handle:
									continue
								require(not covered.intersection(pixels(e[2])))
								covered.update(pixels(e[2]))
							require(covered == pixels(BASE)-pixels(COVER))
		# A paint handler can restore the selected window as the origin for
		# subsequent local clips. The owner still receives each paint message.
		clear_overlay, local, suspend, hide_result = True, B, None, 1
		for name, arg in (("paint_children", address(2)), ("paint_window", JOB)):
			scene(pair, cb, 0, B)
			pair.call(name, arg, limit=500000)
			overlays = [e[3] for e in pair.original.events if e[0] == "paint" and e[1] == 4]
			require(overlays == [4, 0, 0, 0])
		clear_overlay = False
		# A nested paint may already have a selected overlay when it starts.
		suspend = 4
		scene(pair, cb, 0, B)
		pair.write(OVERLAY, 4, 2)
		pair.call("paint_window", JOB, limit=500000)
		require(("show", 0) in pair.original.events)

		# Total occlusion suppresses the current job. An opaque descendant
		# of a transparent sibling can remove the left end of a band.
		local, suspend = 0, None
		scene(pair, cb)
		pair.write(address(6), rect(BASE))
		pair.call("paint_window", JOB)
		require(not pair.original.events)
		scene(pair, cb)
		item(pair, 5, (0, 0, 2, 11), 0, 6, 3)
		require(pair.call("visible_first", 0, results=1))
		require(area(pair.original, REGION) == (3, 0, 15, 3))
		while pair.call("visible_next", results=1):
			require(area(pair.original, REGION)[0] >= 3)

		# A cursor left hidden by a previous region is restored before the
		# first clip. The restore hook can suspend clipping for that region.
		for overlay, local, disable in product((0, 2, 4), (0, B), (False, True)):
			suspend = overlay if disable else None
			hide_result = 1
			scene(pair, cb, 0, local)
			pair.write(OVERLAY, overlay, 2)
			pair.write(HIDDEN, 1, 1)
			require(pair.call("visible_first", 0, results=1))
			m = pair.original
			require(m.events[0] == ("show", 0) and m.events[1][0] == "hide")
			require(m.events[1][1] == area(m, REGION))
			for _ in range(8):
				if not pair.call("visible_next", results=1):
					break
				require(m.events[0] == ("show", 0) and m.events[1][0] == "hide")
			require(not m.read(NESTING))


def verify(pair):
	exercise(pair)
