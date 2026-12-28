"""Verify the same recording observations with the linked serial reply fixture."""
from pathlib import Path

import build
from machine import require
import provider_test
from sd_board_capture import Observe, boot, exercise


class SerialCapture(Observe, provider_test.LinkedCard):
	pass


def verify(archive, owners):
	source = Path(provider_test.__file__).with_name("serial_provider.c")
	sections, entries, imports = build.link_test(archive, owners, application=True, provider=source)
	require(not imports and entries.keys() == owners.keys())
	return exercise(boot(sections, entries, None, None, SerialCapture))
