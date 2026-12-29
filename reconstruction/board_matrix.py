"""Run independent board scenarios in isolated processes, using one application link."""
from concurrent.futures import ProcessPoolExecutor, as_completed
from importlib import import_module

import board_coverage
import build
from machine import require


def execute(name, output, sections, entries, raw, offsets, update):
	# A worker only reads the ELF. Test suites own disjoint reference files.
	build.OUT = output
	suite = import_module(name)
	if suite in board_coverage.BOUNDARIES:
		return suite.verify(sections, entries, raw, offsets)
	if suite in (*board_coverage.PANEL, *board_coverage.CARD):
		result = board_coverage.measure(suite, sections, entries, raw, offsets)
	else:
		result = suite.verify(sections, entries, raw, offsets, update)
	require(result["visits"] and result["visits"].keys() <= entries.keys(), name)
	return result


def collect(suites, sections, entries, raw, offsets, update, jobs):
	names = [suite.__name__ for suite in suites]
	require(len(set(names)) == len(names), "Repeated board scenario")
	require(jobs > 0 and (raw is not None or not update))
	# Keep the original application prefix out of worker requests.
	if raw is not None:
		raw = raw[:304]+bytes(0x8000-304)+raw[0x8000:]
	args = (build.OUT, sections, entries, raw, offsets, update)
	if jobs == 1:
		for name in names:
			yield name, execute(name, *args)
		return
	with ProcessPoolExecutor(max_workers=min(jobs, len(names))) as pool:
		tasks = {pool.submit(execute, name, *args): name for name in names}
		for finished in as_completed(tasks):
			yield tasks[finished], finished.result()
