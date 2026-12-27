"""Derive the public function lists and README from the two indexes and actual test runs."""
from collections import defaultdict
import csv
from io import StringIO
from pathlib import Path

from machine import require

START = "<!-- openq5:progress -->"
END = "<!-- /openq5:progress -->"


def render(indexes, owners, counts):
	require(set(counts) == set(owners) and all(counts.values()), "Missing comparisons")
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
				by_module[path].append((label, cases))
				verified += 1
			writer.writerow([f"0x{offset:05x}", f"0x{index['base'] + offset:08x}", label, status, path, cases])
		target = Path("docs") / (board + ".csv")
		files[target] = table.getvalue()
		rows.append(f"| [{board}]({target.as_posix()}) | {len(entries):,} | {len(named):,} | {verified:,} |")
	require(sum(map(len, by_module.values())) == len(owners), "Entry missing from the index")
	lines = [
		START,
		"| Board and function list | Candidate functions | Recovered names | Tested C rewrites |",
		"| --- | ---: | ---: | ---: |", *rows, "",
		"Each column includes the entries in the next column. A name describes the inferred purpose. "
		"A rewrite must compile for ARM and pass direct comparisons with the original function. "
		"The counts do not measure how much work remains.", "",
		"| F103 source | Rewrites | Comparisons |",
		"| --- | ---: | ---: |",
	]
	for path, functions in sorted(by_module.items()):
		lines.append(f"| [{Path(path).stem}]({path}) | {len(functions)} | {sum(n for _, n in functions):,} |")
	lines += [f"| **Total** | **{len(owners)}** | **{sum(counts.values()):,}** |", END]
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
