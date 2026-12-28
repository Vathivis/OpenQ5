"""Check all 256 length values before the network identifier reaches the display."""
from contextlib import ExitStack

from display_panel_linked import Standalone, startup
from display_qr_field_linked import INPUT
from display_resources_linked import PanelResources
from machine import require
from transfer_buffer import frame
from transfer_status import DEVICE, HOST, PORT_NUMBER, VERSION, status


def exercise(pair):
	m = pair.machines[0]
	resources = PanelResources(pair.rewrite, pair.entries)
	with ExitStack() as stack:
		for machine in pair.machines:
			stack.enter_context(resources.attach(machine, original=machine is not pair.rewrite))
		startup(pair)
		# Use maximum accepted neighboring fields and a changing suffix.
		# Neither the preceding port nor the following version may become
		# part of the text supplied to the QR encoder.
		before = bytes(21)
		require(m.cpu.mem_read(DEVICE, 21) == before)
		reserved = b"XYZ"
		pair.write(DEVICE+21, reserved)
		for width in range(256):
			device = bytes([65+width%26])*width
			version = f"{width:019d}".encode()
			host = b"h"*95
			record = status(name=b"n"*31, key=b"K"*63, host=host, port=5000+width,
				device=device, version=version)
			wire = frame(0, record)
			pair.write(INPUT, wire)
			pair.call("transfer_receive", INPUT, len(wire))
			if width == 20:
				before = device+b"\0"
			require(m.cpu.mem_read(DEVICE, 24) == before+reserved, width)
			require(m.string(HOST) == host and m.read(PORT_NUMBER) == 5000+width)
			require(m.string(VERSION) == version)
			require(m.string(DEVICE) == before.split(b"\0", 1)[0])


def verify(pair):
	pair.reset()
	exercise(pair)


def self_test(sections, entries):
	test = Standalone(sections, entries)
	exercise(test)
	return test.count
