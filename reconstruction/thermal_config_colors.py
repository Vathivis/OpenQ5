"""Verify the stored colors against the actual menu, browser, caption and label calls."""
from itertools import product
from struct import pack
from unittest.mock import patch

from display_leveling import PAGE, UI, menu_fixture
import display_print_test as labels
from machine import FLASH, require
import sd_browser_page as browser
import sd_config_init as c
from storage_replies import PAGE as SCAN, replies

CELLS = (0x5e0, 0x5e4, 0x5e8, 0x5ec, 0x5f4, 0x5f0, 0x5f8, 0x5fc)
DEFAULTS = dict(font_select=1, text_background=1, ui_set_code=1)
STYLE, EFFECT = 0x200027c8, 0x200028ac
TEXT = dict(text_background=1, text_foreground=1, draw_text_at=3, set_label=2,
	caption_foreground=2, caption_background=2, caption_text=2)


def restore(pair, colors, edges):
	pair.reset()
	pair.write(c.MIRROR+c.PROBE, c.MAGIC)
	pair.write(c.MIRROR+c.VERSION, c.CURRENT)
	for cell, value in zip(CELLS, colors, strict=True):
		pair.write(c.MIRROR+cell, value)
	pair.write(c.MIRROR+0x600, edges)
	pair.call("store_config_defaults")
	m = pair.original
	require(not m.events and m.cpu.mem_read(UI+4, 32) == pack("<8I", *colors))
	require(m.read(UI+0x92, 1) == edges & 255)


def defaults(pair, colors, edges):
	# C can inline the button style helpers. Run the stores on both
	# machines and compare the style words rather than their call sites.
	pair.write(EFFECT, 0x12345678)
	with menu_fixture(pair, DEFAULTS):
		pair.call("menu_defaults")
	m = pair.original
	require(m.events == [("font_select", FLASH+0x691b4), ("text_background", colors[0]), ("ui_set_code", 6)])
	require(m.cpu.mem_read(STYLE, 28) == pack("<7I", colors[0], colors[0], 0,
		colors[1], colors[1], 0, FLASH+0x691b4))
	require(m.read(EFFECT) == (0x12345678 if edges & 255 == 1 else FLASH+0x72ba4))
	return tuple(m.events)


def names(pair, colors):
	def supply(m, site):
		# Supply a single scan reply. All formatting and drawing calls
		# below the mapped page are captured by the browser fixture.
		require(site == SCAN and not m.read(browser.ROWS, 1))
		m.write(browser.NAMES, b"example.gco\0")
		m.write(browser.ROWS, 1, 1)
		m.write(browser.STATE, 2, 1)

	with pair.intercept(*browser.CALLS), replies(pair, (SCAN,), supply):
		browser.screen(pair)
		pair.call("browser_page")
	m = pair.original
	want = [("text_foreground", colors[1])]
	want.extend(("button_default_foreground", colors[4], state) for state in range(2))
	want.extend(("button_default_background", colors[5], state) for state in range(2))
	require([e for e in m.events if e[0] in {v[0] for v in want}] == want, m.events)
	require(sum(e[0] == "display_file_name" for e in m.events) == 1)
	return tuple(m.events)


def status(pair, colors, tools):
	m = pair.original
	log = []
	labels.sensors(pair, tools)
	pair.write(PAGE, 3, 1)
	pair.write(labels.PRINT+14, 0x37, 2)
	pair.write(labels.PRINT+3, 1, 1)
	with patch.dict(labels.SIZES, {0x25884: 2}), labels.print_fixture(pair, dict(TEXT, format=4)):
		pair.call("print_time_label")
		require(m.events[:2] == [("caption_foreground", 0x37, colors[3]),
			("caption_background", 0x37, colors[2])], m.events)
		log.extend(m.events)
		for name in ("home_tool_labels", "print_tool_labels"):
			pair.call(name)
			require(m.events[0] == ("text_background", colors[6]))
			require(not any(e[0] == "text_foreground" for e in m.events))
			require(any(e[0] in ("draw", "button") for e in m.events))
			log.extend(m.events)
	return tuple(log)


def verify(pair):
	for fill, tools, edges in product((0, 0xff000000), (1, 2), (0, 1, 2, 0x88443301)):
		distinct = tuple(fill | ((i+1)*0x10203) for i in range(8))
		logs = []
		for value in (distinct[-1], 0, 0xffffff, 0xab357dfe):
			colors = (*distinct[:-1], value)
			restore(pair, colors, edges)
			logs.append((defaults(pair, colors, edges), names(pair, colors), status(pair, colors, tools)))
		# The eighth word persisted but no tested drawing call used it.
		require(all(events == logs[0] for events in logs))
