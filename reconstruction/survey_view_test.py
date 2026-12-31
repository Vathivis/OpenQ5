"""Check the local viewer against square and three-ring survey exports."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from grid_results import inner_mean, point, ring_point, save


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
	assert.equal(model.rings, heights.length === 208);
	assert.equal(new Set(model.points.map(p => p.order)).size, heights.length);
	for (const [k, p] of model.points.entries()) {
		const {row, col, order, radius, j} = p;
		if (k < 100) assert.equal(order, row*n + (row % 2 ? n-1-col : col));
		else {
			assert.equal(order, k);
			assert.equal(radius, 83 + 6 * Math.floor((k - 100) / 36));
			assert.equal(j, (k - 100) % 36);
		}
	}
	const lines = csv.trimEnd().split(/\\r?\\n/);
	const altered = [lines.slice(0, -1), [...lines, lines[1]], [lines[0], lines[2], lines[1], ...lines.slice(3)]];
	for (const [pos, value] of [[0,"-1"], [1,"00"], [2,"999"], [3,"?"], [4,"1439"], [4,"1641"],
			[4,""], [4,"1546.0"], [4,"=12"], [5,"0.01"], [6,"1"], [7,"NaN"]]) {
		const fields = lines[1].split(",");
		fields[pos] = value;
		altered.push([lines[0], fields.join(","), ...lines.slice(2)]);
	}
	if (model.rings) {
		for (const [line, field, value] of [[11,1,"10"], [100,4,"8"], [101,0,"99"], [101,2,"grid"],
			[101,3,"0"], [101,4,"0"], [101,5,"89"], [101,6,"1"], [143,7,"-88.9875"], [143,8,"0.0125"],
			[208,9,"1641"], [208,10,"0"], [208,11,"0"], [208,12,"0"]]) {
			const changed = [...lines], fields = changed[line].split(",");
			fields[field] = value;
			changed[line] = fields.join(",");
			altered.push(changed);
		}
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
				[1546]*100, [1440, 1640]*50, [1540+(i == 44) for i in range(100)],
				[1440+(i*53)%201 for i in range(208)], [1640]*208)):
			csv = Path(work)/f"survey{n}.csv"
			save(csv, heights)
			size = 5 if len(heights) == 25 else 10
			radius = 6160 if len(heights) == 208 else 7600
			coords = [point(*divmod(i, size), size, radius=radius) for i in range(size*size)]
			if len(heights) == 208:
				coords.extend(ring_point(k, j) for k in range(3) for j in range(36))
			test_files.append(dict(csv=csv.read_bytes().decode("ascii"), heights=heights, coords=coords,
				mean=inner_mean(heights)))
	subprocess.run(["node", "-e", core+harness], input=json.dumps(test_files), text=True, check=True)


if __name__ == "__main__":
	verify()
