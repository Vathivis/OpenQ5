"""Exercise OpenQ5 replacements separately from the mapped function count."""
from collections import Counter
from io import BytesIO
from struct import pack

from elftools.elf.elffile import ELFFile

import build
import card_job_test
import fatal_service_test
import grid_service_test as grid
import profile_provider_test as profile
import recovery_service_test
import record_service_test
import sd_provider_missing
import sd_provider_paths
import sd_provider_paused
import sd_provider_retry
import thermal_board_axes as axes
import thermal_board_config as thermal
import thermal_board_endstops as stops
import thermal_board_geometry as geometry
import thermal_board_motors as motors
import thermal_board_power as power
from machine import require
from provider_test import REPLACEMENT
from service_coverage import provider_site
from sd_profile import read_config
from thermal_board_serial import WIFI

FIELDS = (*thermal.FIELDS, *axes.FIELDS, *geometry.FIELDS, *stops.FIELDS, *motors.FIELDS, *power.FIELDS, WIFI)


def check_fields(sections, entries, provider, data, source):
	ui, mirror, changed, events = profile.test_card(sections, entries, provider, data)
	for field in FIELDS:
		want = field.packed(getattr(field, source))
		require(ui[field.ui:field.ui+len(want)] == want, field.key, source)
	# Compare the retained state of the known tail with the test that
	# isolates it. The added fields affect only startup RAM.
	return mirror, changed, events


def reader(sections, entries, data):
	elf = ELFFile(BytesIO((build.OUT/build.SERVICE_MAIN.with_suffix(".elf").name).read_bytes()))
	provider = build.symbols(elf)["openq5_resume"] & ~1
	require(len({f.key for f in FIELDS}) == len(FIELDS))
	sample = "".join(f">{f.key} {f.sample} # test\r\n" for f in FIELDS).encode()
	cases = [(sample, "sample")] + ([(data, "profile")] if data is not None else [])
	for content, kind in cases:
		retained = check_fields(sections, entries, provider, content, kind)
		require(retained == profile.test_card(*tail_inputs(), content)[1:], "Unexpected persistence", kind)
	# Keep complete keys and valid scalar inputs. Later invalid records
	# must leave the preceding valid values unchanged.
	edge = (b">DRIVE_SYSTEM:3\n>DRIVE_SYSTEM_extra 0\n>DRIVE_SYSTEM -1\n>DRIVE_SYSTEM 256\n"
		b">ZAXIS_STEPS_PER_MM 81.5\n>ZAXIS_STEPS_PER_MM 80mm\n>ZAXIS_STEPS_PER_MM inf\n"
		b">X_HOME_DIR -1\n>X_HOME_DIR -129\n>X_HOME_DIR 128\n"
		b">cfg_filament_load_speed 720\n>cfg_filament_load_speed 4294967296\n"
		b">YAXIS_STEPS_PER_MM 82.5\n>YAXIS_STEPS_PER_MM\t83.25")
	ui, mirror, changed, events = profile.test_card(sections, entries, provider, edge)
	require(ui[0x220] == 3 and ui[0x298] == 255 and not changed and not events)
	require(ui[0x22c:0x234] == pack("<ff", 83.25, 81.5) and ui[0xa0:0xa4] == pack("<I", 720))
	require(not any(mirror))
	return len(FIELDS)


def tail_inputs():
	# Read the independently linked tail fixture from the same build.
	elf = ELFFile(BytesIO((build.OUT/profile.ProfileBoard.executable).read_bytes()))
	names = build.symbols(elf)
	sections = {s["sh_addr"]: s.data() for s in elf.iter_sections() if s["sh_flags"] & 2 and s.data_size}
	entries = {k: v & ~1 for k, v in names.items() if k.startswith("q5_")}
	return sections, entries, names["openq5_resume"] & ~1


def exercise(sections, entries, directory):
	data = read_config(directory) if directory is not None else None
	fields = reader(sections, entries, data)
	b = grid.boot(sections, entries, None, delta=False)
	grid.check_motion(b, (78.74, 78.74, 400, 90), 150)
	override = (b">DRIVE_SYSTEM 3\n>ZAXIS_STEPS_PER_MM 81.5\n"
		b">EXT0_STEPS_PER_MM 320\n>MIN_EXTRUDER_TEMP 180\n")
	b = grid.boot(sections, entries, override, delta=True)
	grid.check_motion(b, (81.5, 81.5, 81.5, 320), 180)
	layouts = grid.layouts(sections, entries, data)
	control = card_job_test.verify(sections, entries)
	recovery = recovery_service_test.verify(sections, entries)
	paths = sd_provider_paths.exercise(sections, entries)
	paused = sd_provider_paused.run(sections, entries)
	retry = sd_provider_retry.run(sections, entries)
	missing = sd_provider_missing.check(sections, entries)
	record = record_service_test.verify(sections, entries)
	fatal = fatal_service_test.verify(sections, entries)
	return dict(fields=fields, layouts=layouts, requests=control, recovery=recovery, paths=paths,
		paused=paused, retry=retry, missing=missing, record=record, fatal=fatal)


def verify(sections, entries, directory=None):
	hits = Counter()

	def observe(machine, stage, pointer):
		hits[provider_site(machine, stage, pointer)] += 1

	token = REPLACEMENT.set(observe)
	try:
		result = exercise(sections, entries, directory)
	finally:
		REPLACEMENT.reset(token)
	return dict(**result, visits=hits)
