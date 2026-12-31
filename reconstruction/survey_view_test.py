"""Compare the local survey viewer with the exported DEV-16 and DEV-17 CSV files."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from grid_results import inner_mean, point, save


def verify():
	source = Path("tools/q5-survey.html").read_text(encoding="utf-8")
	core = source.split('<script id="survey-core">')[1].split("</script>")[0]
	harness = """
const inputs = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const assert = require("node:assert/strict");
const example = readSurvey(exampleSurvey());
assert.deepEqual(example.points.map(p => p.z), inputs[0].heights);
let rejected = 0;
for (const item of inputs) {
	const {csv, heights, coords, mean} = item;
	const model = readSurvey(csv);
	assert.equal(model.mean, mean);
	assert.equal(model.low, Math.min(...heights));
	assert.equal(model.high, Math.max(...heights));
	assert.deepEqual(model.points.map(p => p.z), heights);
	assert.deepEqual(model.points.map(p => [p.x, p.y]), coords);
	assert.deepEqual(model.points.map(p => p.diff), heights.map(z => z - mean));
	const n = model.size;
	for (const {row, col, order} of model.points)
		assert.equal(order, row*n + (row % 2 ? n-1-col : col));
	const lines = csv.trimEnd().split(/\\r?\\n/);
	const altered = [lines.slice(0, -1), [...lines, lines[1]], [lines[0], lines[2], lines[1], ...lines.slice(3)]];
	for (const [pos, value] of [[0,"-1"], [1,"00"], [2,"999"], [3,"?"], [4,"1439"], [4,"1641"],
			[4,""], [4,"1546.0"], [4,"=12"], [5,"0.01"], [6,"1"], [7,"NaN"]]) {
		const fields = lines[1].split(",");
		fields[pos] = value;
		altered.push([lines[0], fields.join(","), ...lines.slice(2)]);
	}
	for (const data of altered) {
		assert.throws(() => readSurvey(data.join("\\n")));
		rejected++;
	}
}
console.log("PASS", inputs.length, "CSV files and", rejected, "rejected surveys");
"""
	test_files = []
	with TemporaryDirectory() as work:
		for n, heights in enumerate(([1450+(i*37)%101 for i in range(100)], [1440+i*8 for i in range(25)],
				[1546]*100, [1440, 1640]*50, [1540+(i == 44) for i in range(100)])):
			csv = Path(work)/f"survey{n}.csv"
			save(csv, heights)
			size = 10 if len(heights) == 100 else 5
			coords = [point(*divmod(i, size), size) for i in range(len(heights))]
			test_files.append(dict(csv=csv.read_bytes().decode("ascii"), heights=heights, coords=coords,
				mean=inner_mean(heights)))
	subprocess.run(["node", "-e", core+harness], input=json.dumps(test_files), text=True, check=True)


if __name__ == "__main__":
	verify()
