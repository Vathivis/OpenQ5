// Run the PC model with only two imports. File descriptor 0 is an already
// open, read-only job file. No web server or JavaScript packages are needed.
import {fstatSync, readFileSync, readSync} from "node:fs";

const [binary, config, correct, resume] = process.argv.slice(2);
const file = fstatSync(0);
if (!file.isFile() || !file.size || file.size > 0xffffffff) throw new Error("Invalid input file");
const profile = Buffer.from(config, "hex");
if (profile.length > 128) throw new Error("Invalid profile size");
const module = new WebAssembly.Module(readFileSync(binary));
const output = [];
const model = {
	read(position, address, count) {
		const bytes = new Uint8Array(api.memory.buffer, address, count);
		return readSync(0, bytes, 0, count, position >>> 0) === count;
	},
	report(address) {
		const data = Buffer.from(api.memory.buffer);
		const end = data.indexOf(0, address);
		if (end < 0) throw new Error("Missing report terminator");
		output.push(data.toString("ascii", address, end));
	}
};
const api = new WebAssembly.Instance(module, {model}).exports;
new Uint8Array(api.memory.buffer, api.profile(), profile.length).set(profile);
let state = api.start(file.size, profile.length, Number(correct));
const survey = profile.length ? output.splice(0, 11) : null;
let resumed = 0;
while (state === 2 && resume === "1") {
	output.length = 0;
	state = api.resume();
	resumed++;
}
process.stdout.write(JSON.stringify({survey, state, resumed, output}));
