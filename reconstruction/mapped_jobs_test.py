"""A small original config caller check for the SERVICE_MAIN application link."""
from grid_service_test import Profile
from machine import require
from mapped_jobs import CONFIG_FILE, MappedJobs
from sd_board_mount import Volume, compare
from sd_profile import PATH


def verify(sections, entries, raw, offsets):
	# A fresh FAT16 card, no profile. Both sides use the real reader
	# and the same defaults. No test-side volume registration.
	calls = MappedJobs(raw, offsets)
	v = Volume(7000, 1, 0)
	boards = []
	for original in (True, False):
		b = Profile(sections, dict(entries), bytes(2048), False)
		b.attach_card(v, 2, v.blocks, False)
		if original:
			calls.attach(b.m, b.entries, (CONFIG_FILE,), callers=("q5_config_init",),
				linked=tuple("q5_"+name for name in b.devices))
		b.start(0x5a)
		require(b.opens[0] == (PATH, 1) and not b.registered)
		require(b.disk.blocks == v.blocks)
		boards.append(b)
	compare(boards, "config_init with no settings file")
	for b in boards:
		b.send(b"M114\n")
		require(b.uart[-1] == b"M114\nok 0\r\nX:0.00 Y:0.00 Z:0.000 E:0.0000\r\n")
	compare(boards, "first serial response")
	require(calls.calls == {CONFIG_FILE: 1})
	return dict(starts=2, comparisons=2, calls=1)
