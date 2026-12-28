"""Check both paths before any recovery confirmation or other touch input."""
from thermal_fatal_restart import exercise


def verify(sections, entries, directory=None):
	return exercise(sections, entries, confirm=True)
