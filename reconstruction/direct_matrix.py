"""Run each direct comparison suite on its own two ARM machines."""
from concurrent.futures import ProcessPoolExecutor, as_completed
from importlib import import_module

import build
from machine import Comparison, require
import partial_coverage


def execute(name, output, raw, index, sections, entries, imports):
	build.OUT = output
	pair = Comparison(raw, index, sections, entries, imports)
	suite = import_module(name)
	try:
		trace = partial_coverage.observe(pair, index["partial_blocks"], suite.verify)
	except Exception as exc:
		raise AssertionError(name, "direct comparison failed") from exc
	return pair.counts, pair.original.boundary_hits, trace


def collect(suites, raw, index, sections, entries, imports, jobs):
	names = [suite.__name__ for suite in suites]
	require(len(set(names)) == len(names), "Repeated comparison suite")
	require(jobs > 0)
	# Workers need only the mapped application and the entry table.
	# Each pair starts with fresh RAM, peripheral banks and visit counts.
	mapped = bytes(0x8000) + raw[0x8000:]
	table = {"functions": [{"name": f["name"], "entry": f["entry"]} for f in index["functions"]]}
	table["partial_blocks"] = partial_coverage.layout(index)
	args = (build.OUT, mapped, table, sections, entries, imports)
	if jobs == 1:
		for name in names:
			yield name, *execute(name, *args)
		return
	with ProcessPoolExecutor(max_workers=min(jobs, len(names))) as pool:
		tasks = {pool.submit(execute, name, *args): name for name in names}
		for finished in as_completed(tasks):
			yield tasks[finished], *finished.result()
