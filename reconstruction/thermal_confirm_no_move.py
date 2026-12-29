"""Check the pre-touch prompt with a file that has no restart move."""
from thermal_fatal_restart import exercise
from thermal_provider_fatal import JOB


def verify(sections, entries, directory=None):
	return exercise(sections, entries, confirm=True, data=JOB)
