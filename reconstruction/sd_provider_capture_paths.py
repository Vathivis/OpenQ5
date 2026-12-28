"""Verify the same path observations with the linked serial reply fixture."""
from pathlib import Path

import build
from machine import require
import provider_test
from sd_board_capture import boot
from sd_board_capture_paths import exercise
from sd_provider_capture import SerialCapture


def verify(archive, owners):
	source = Path(provider_test.__file__).with_name("serial_provider.c")
	sections, entries, imports = build.link_test(archive, owners, application=True, provider=source)
	require(not imports and entries.keys() == owners.keys())
	return exercise(boot(sections, entries, None, None, SerialCapture))
