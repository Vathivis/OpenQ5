"""Derive the public function lists and README from the two indexes and actual test runs."""
from collections import defaultdict
import csv
from io import StringIO
from pathlib import Path

from machine import require

START = "<!-- openq5:progress -->"
END = "<!-- /openq5:progress -->"

# Keep incomplete entry points visible without counting them as tested rewrites.
PARTIAL = {
	"q5_browser_page": "The directory scan leaves the application. Setup and the continuation have separate tests.",
	"q5_dialog_event": "Confirm actions for dialog types 1 and 2 leave the mapped application.",
	"q5_read_temperature": "Six sensor types reference missing tables. The comparison stops before the address-zero load.",
}


def code_size(index, functions):
	"""Count shared blocks only once. The atlas partitions the instruction ranges."""
	starts = {start for f in functions for start in f["blocks"]}
	return sum(b["end"] - b["start"] for b in index["blocks"] if b["start"] in starts)


def render(indexes, owners, counts, flows):
	require(set(counts) == set(owners) and all(counts.values()), "Missing comparisons")
	require(PARTIAL.keys() <= owners.keys(), "Unknown partial function", PARTIAL.keys() - owners.keys())
	complete = owners.keys() - PARTIAL.keys()
	rows, files = [], {}
	by_module = defaultdict(list)
	for index in indexes:
		board = index["board"]
		entries = index["functions"]
		named = [f["name"] for f in entries if f["name"]]
		require(len(set(named)) == len(named), board, "Duplicate name")
		require(len({f["entry"] for f in entries}) == len(entries), board, "Duplicate entry")
		table = StringIO()
		writer = csv.writer(table, lineterminator="\n")
		writer.writerow(["File offset", "Flash address", "Name", "Status", "Source", "Comparisons"])
		verified = 0
		for f in sorted(entries, key=lambda x: x["entry"]):
			offset, label = f["entry"], f["name"] or ""
			symbol = "q5_" + label
			status, path, cases = "named" if label else "candidate", "", ""
			if board == "F103" and symbol in owners:
				status, path, cases = "rewritten", owners[symbol].as_posix(), counts[symbol]
				if symbol in PARTIAL:
					status = "partial"
				else:
					by_module[path].append((label, cases))
					verified += 1
			writer.writerow([f"0x{offset:05x}", f"0x{index['base'] + offset:08x}", label, status, path, cases])
		target = Path("docs") / (board + ".csv")
		files[target] = table.getvalue()
		rows.append(f"| [{board}]({target.as_posix()}) | {len(entries):,} | {len(named):,} | {verified:,} |")
	require(sum(map(len, by_module.values())) == len(complete), "Entry missing from the index")
	main = next(index for index in indexes if index["board"] == "F103")
	named = [f for f in main["functions"] if f["name"]]
	rewritten = [f for f in named if "q5_"+f["name"] in complete]
	redirected = {name for run in flows for name in run["redirected"]}
	require(redirected and redirected <= complete, "Unknown or partial command test functions", redirected - complete)
	lines = [
		START,
		"| Board and function list | Candidate functions | Recovered names | Tested C rewrites |",
		"| --- | ---: | ---: | ---: |", *rows, "",
		"Each column includes the entries in the next column. A name describes the inferred purpose. "
		"A rewrite must compile for ARM and pass direct comparisons with the original function. "
		"The counts do not measure how much work remains.", "",
		f"The F103 index identifies **{main['coverage']['code']:,} bytes** of instructions. "
		f"Named functions cover {code_size(main, named):,} of these bytes. "
		f"Functions with C rewrites cover {code_size(main, rewritten):,}. "
		"Each shared block counts once. These numbers describe the original code, not test coverage.", "",
		f"The [G-code tests](reconstruction/command_check.py) redirect calls to **{len(redirected)} rewrites** "
		f"in the stock application. They compare {sum(r['commands'] for r in flows):,} commands, "
		f"{sum(r['segments'] for r in flows):,} motion segments and {sum(r['contacts'] for r in flows):,} "
		"simulated probe contacts across both tower calculation modes.", "",
		"| F103 source | Rewrites | Comparisons |",
		"| --- | ---: | ---: |",
	]
	for path, functions in sorted(by_module.items()):
		lines.append(f"| [{Path(path).stem}]({path}) | {len(functions)} | {sum(n for _, n in functions):,} |")
	lines += [f"| **Total** | **{len(complete)}** | **{sum(counts[k] for k in complete):,}** |"]
	for name, reason in PARTIAL.items():
		lines += ["", f"Partial work excluded from these totals includes [`{name}`]({owners[name].as_posix()}) "
			f"with {counts[name]:,} comparisons. {reason}"]
	lines.append(END)
	readme = Path("README.md")
	text = readme.read_text(encoding="utf-8")
	require(text.count(START) == text.count(END) == 1 and text.index(START) < text.index(END),
		"Missing or duplicated tracker delimiters")
	files[readme] = text[:text.index(START)] + "\n".join(lines) + text[text.index(END) + len(END):]
	return files


def sync(files, update):
	stale = []
	for path, expected in files.items():
		if not path.exists() or path.read_text(encoding="utf-8") != expected:
			if update:
				path.write_text(expected, encoding="utf-8", newline="\n")
			else:
				stale.append(str(path))
	if stale:
		raise SystemExit("Run with --update to refresh " + ", ".join(stale))
