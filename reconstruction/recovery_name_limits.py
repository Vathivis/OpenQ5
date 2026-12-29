"""Verify the recovery name boundary and a surviving record on a fresh start."""
from contextlib import ExitStack

from card_job_test import ControlPanel, Services
from cold_start import PROFILE, Volume
from display_leveling import PAGE
from machine import require
from profile_provider_test import Independent, card, opened
from sd_blocks import LOCKS, VOLUME
from sd_board_browser import press
from sd_board_complete import foreground
from sd_board_mount import PFT
from sd_board_restore import JOB
from sd_board_select import CANCEL
from sd_command_service import SELECTED
from sd_files import FILE
from sd_position import ACTIVE, RECORD
from sd_provider_pending_controls import FATS, SAVED
from sd_provider_stale_name import NEXT, PATH_AT, saved_name
from sd_reopen import STATUS
from thermal_board_test import h, link
from thermal_tune_boundary import sets


SHORT = b"1:/SHORT.GCO"
DISABLED = b"SD recovery disabled: path too long\r\n"
DECLINED = b"Error:SD request failed\r\n"


def volume_for(sections, entries, clusters, path):
	fs, _ = card(Independent(sections, entries), clusters, 2, PROFILE)
	for name, data in ((path, NEXT), (SHORT, NEXT), (PFT, SAVED.ljust(512, b"\0"))):
		require(not fs.call(opened, name, 7))
		fs.write(data)
		fs.close()
	volume = Volume(clusters, 1, 0)
	volume.blocks = dict(fs.disks[0].blocks)
	return volume


def quiet(b):
	require(not sets(b.m) and not any(link.pulses(b.m.events)))
	require(not b.m.read(h.FIRST+12) and not b.m.read(h.BED+12))


def send(b, command, suffix=b""):
	b.send(command+b"\n")
	require(b.uart[-1] == command+b"\nok 0\r\n"+suffix, command, b.uart[-1])
	quiet(b)


def start(b, path, direct, previous, response):
	if direct:
		send(b, b"M32 "+path[3:], response)
	else:
		send(b, b"M23 "+path[3:], b" Size:32\r\nFile selected\r\n")
		saved_name(b, previous)
		send(b, b"M24", response)


def exercise(sections, entries, panel, clusters, size, direct):
	path = b"1:/"+b"A"*(size-7)+b".GCO"
	require(len(path) == size)
	volume = volume_for(sections, entries, clusters, path)
	image = bytearray(2048)
	image[PATH_AT:PATH_AT+len(JOB)] = JOB
	fits = size < 32
	with ExitStack() as stack:
		b = Services(sections, entries, image, True)
		b.connect(stack, panel, volume, dict(volume.blocks), False)
		b.start(0x55)
		m = b.m
		require(m.read(PAGE, 1) == 21 and m.read(RECORD, 1) == 0xa8)
		press([b], CANCEL, 1)
		require(m.read(PAGE, 1) == 1 and m.read(RECORD, 1) == 0xa9)
		saved_name(b, JOB)
		after_cancel = dict(b.disk.blocks)
		start(b, path, direct, JOB, b"" if fits else DISABLED)
		require(m.read(FILE+ACTIVE, 1) == m.read(STATUS, 1) == 1 and m.string(SELECTED) == path)
		require(m.read(FILE) == m.read(LOCKS) == VOLUME)
		saved_name(b, path if fits else b"")
		foreground([b], "first command after a new job")
		require(b.uart[-1] == b"Fanspeed:41\r\n")
		quiet(b)
		require(((PFT, 18) in b.opens) == fits)
		require((b.disk.blocks != after_cancel) == fits)
		disk, retained = dict(b.disk.blocks), bytes(b.eeprom)
		if fits:
			# Release closes the selected file but leaves its record. A
			# different file may be selected. It must not be activated.
			send(b, b"M22")
			send(b, b"M21")
			start(b, SHORT, direct, path, DECLINED)
			require(not m.read(FILE+ACTIVE, 1) and not m.read(STATUS, 1))
			require(not m.read(FILE) and not m.read(LOCKS))
			saved_name(b, path)
			require(b.disk.blocks == disk and b.eeprom == retained)
		b.check()
	with ExitStack() as stack:
		b = Services(sections, entries, retained, True)
		b.connect(stack, panel, volume, dict(disk), False)
		b.start(0x55)
		m = b.m
		require(m.read(PAGE, 1) == (21 if fits else 1))
		require(m.read(RECORD, 1) == (0xa8 if fits else 0xa9))
		require(m.string(SELECTED) == (path if fits else b"notValid"))
		saved_name(b, path if fits else b"")
		require(not m.read(FILE+ACTIVE, 1) and not m.read(FILE) and not m.read(LOCKS))
		require(b.disk.blocks == disk)
		quiet(b)
		b.check()


def verify(sections, entries):
	panel = ControlPanel(sections, entries)
	for clusters in FATS:
		for size in (31, 32):
			for direct in (True, False):
				exercise(sections, entries, panel, clusters, size, direct)
	return dict(starts=12, restarts=12, saved=6, disabled=6, stale_blocked=6)
