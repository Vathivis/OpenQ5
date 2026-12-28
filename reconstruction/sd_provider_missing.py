"""A failed retry can leave a paused job with a name and no FAT reader."""
from collections import Counter

from dispatch_m_test import NAME
from display_dispatch_test import FLAGS
from machine import require
from sd_blocks import LOCKS, VOLUME, VOLUMES
from sd_board_complete import foreground
from sd_board_resume import FAN, JOB
from sd_board_retry_queue import OLD
from sd_board_swap import card
from sd_command_service import SELECTED
from sd_files import FILE, POSITION
from sd_position import ACTIVE, MOUNTED, OFFSET
from sd_provider_paths import link
from sd_provider_retry import fault, start
from sd_reopen import STATUS
from sd_selection_cases import OTHER, media

ERROR = b"Error:SD request failed\r\n"


def exercise(sections, entries, clusters, problems):
	b = start(sections, entries, card(OLD, clusters=clusters))
	m = b.m
	fault(b, card(None, clusters=clusters), (1014,))
	require(m.string(SELECTED) == JOB and not m.read(FLAGS, 1))
	require(m.read(STATUS, 1) == 2 and not m.read(FILE) and not m.read(LOCKS))
	opens = len(b.opens)
	# If M24 fails, the next poll must not retry the same resume bit.
	b.send(b"M24\n")
	response, flags = b.uart[-1], m.read(FLAGS, 1)
	foreground([b], "poll after rejected resume")
	if flags or response.count(ERROR) != 1 or b.uart[-1]:
		problems.append((clusters, "M24", flags, response, b.uart[-1]))
	foreground([b], "another poll")
	require(not b.uart[-1] and not m.read(FLAGS, 1))
	# Keep the paused selection until an explicit release, even if the
	# failed reopen already cleared the volume pointer.
	for cmd in (b"M32 SECOND.GCO", b"M23 SECOND.GCO"):
		b.send(cmd+b"\n")
		require(b.uart[-1].endswith(ERROR) and len(b.opens) == opens)
		if m.string(SELECTED) != JOB or (cmd.startswith(b"M23 ") and m.string(NAME) != JOB):
			problems.append((clusters, cmd, m.string(SELECTED), m.string(NAME)))
		require(m.read(STATUS, 1) == 2 and not m.read(FILE+ACTIVE, 1) and not m.read(FLAGS, 1))
		require(not m.read(FILE) and not m.read(LOCKS) and m.read(POSITION) == m.read(FILE+OFFSET) == 512)
	b.send(b"M27\n")
	require(b.uart[-1].endswith(b"SD printing byte 512/526\r\n") and len(b.played) == 1)
	b.send(b"M22\n")
	require(not m.read(STATUS, 1) and not m.read(VOLUMES+4) and not m.read(FILE+MOUNTED, 1))
	# Mount a good card and check that a fresh M32 can use the second job.
	b.cards.append(media(clusters))
	b.send(b"M21\n")
	require(not b.cards and m.read(VOLUMES+4) == VOLUME and m.read(FILE+MOUNTED, 1))
	b.send(b"M32 SECOND.GCO\n")
	require(m.string(SELECTED) == OTHER and m.read(FILE) == m.read(LOCKS) == VOLUME)
	require(m.read(FILE+ACTIVE, 1) == m.read(STATUS, 1) == 1 and not m.read(FILE+OFFSET))
	foreground([b], "replacement job")
	require(m.read(FAN, 1) == 48 and m.read(POSITION) == m.read(FILE+OFFSET) == 9)
	require(len(b.played) == 2 and b.played[-1][0] == b"M106 S48")
	b.send(b"M22\n")
	require(not m.read(FILE) and not m.read(LOCKS) and not m.read(VOLUMES+4))
	b.check()
	return dict(boots=1, rejected=3, requests=len(b.requests), jobs=len(b.played), sdio=len(b.served))


def check(sections, entries):
	total, problems = Counter(), []
	for clusters in (1000, 5000, 90000):
		total.update(exercise(sections, entries, clusters, problems))
	require(not problems, "request consumed twice or paused selection changed", problems)
	return dict(total)


def verify(archive, owners):
	return check(*link(archive, owners))
