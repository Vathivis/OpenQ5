"""Collect C entry counters from connected runs with independent sector and panel checks."""
from collections import Counter

import board_link
import display_identifier_board
import display_qr_routes_board
import display_targets_board
import display_wake_board
import sd_board_complete
import sd_board_devices
import sd_board_irq
import sd_board_mount
import sd_board_resume
import sd_board_touch
from machine import require

PANEL = (display_targets_board, display_identifier_board, display_wake_board, display_qr_routes_board)
CARD = (sd_board_mount, sd_board_resume, sd_board_irq, sd_board_devices, sd_board_touch, sd_board_complete)


def measure(suite, sections, entries, raw, offsets):
	# Retain counter references only. Sessions may use hundreds of machines.
	counters = []
	token = board_link.RESET_COUNTS.set(counters)
	try:
		if suite in PANEL:
			states = suite.verify_board(sections, entries, raw, offsets)
			result = dict(resets=1, commands=1, states=states)
		else:
			result = suite.verify(sections, entries, raw, offsets)
	finally:
		board_link.RESET_COUNTS.reset(token)
	require(len(counters) == result["resets"], suite.__name__, len(counters), result)
	visits, interrupts = Counter(), Counter()
	for called, handled in counters:
		visits.update(called)
		interrupts.update(handled)
	return dict(starts=len(counters), commands=result.get("commands", result.get("serial")),
		visits=visits, interrupts=interrupts, checks=result)
