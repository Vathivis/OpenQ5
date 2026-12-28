"""Compare every placement store with normal startup data and both ID encodings."""
from contextlib import ExitStack

from display_identifier_board import ALPHA, LOWER
from display_identifier_span_board import BASE, END, observe, check
from display_panel_linked import Standalone, entry, startup
from display_qr_field_linked import INPUT
from display_qr_test import VERSION
from display_resources_linked import PanelResources
from machine import require
from transfer_status import DEVICE, status


def exercise(pair):
	resources = PanelResources(pair.rewrite, pair.entries)
	with ExitStack() as stack:
		for m in pair.machines:
			stack.enter_context(resources.attach(m, original=m is not pair.rewrite))
		for version, field in ((1, ALPHA), (2, LOWER)):
			startup(pair)
			record = status(device=field)
			pair.write(INPUT, record)
			pair.call("transfer_status", INPUT, len(record))
			with ExitStack() as hooks:
				traces = []
				for m in pair.machines:
					pcs = {k: entry(pair, m, k) for k in ("q5_qr_place", "q5_qr_mask")}
					traces.append(hooks.enter_context(observe(m, pcs)))
				require(pair.call("qr_encode", DEVICE, results=1, limit=1800000) == 1)
			require(traces[0] == traces[-1] and pair.rewrite.read(VERSION) == version)
			expected = check(traces[-1], version)
			# Replay just the captured placement. Write hooks on the outer
			# encoder can interfere with predicated memory accesses.
			(_, before), (_, after) = traces[-1]
			pair.write(BASE, before)
			with ExitStack() as hooks:
				for m in pair.machines:
					hooks.callback(m.cpu.ctl_flush_tb)
					hooks.callback(m.cpu.hook_del, m.trace_writes(BASE, END-BASE))
					m.cpu.ctl_flush_tb()
				pair.call("qr_place")
				for m in pair.machines:
					require(m.events == [("write", address, 1, color) for address, color in expected])
					require(m.cpu.mem_read(BASE, END-BASE) == after)


def self_test(sections, entries):
	test = Standalone(sections, entries)
	exercise(test)
	return test.count


def verify(pair):
	pair.reset()
	exercise(pair)
