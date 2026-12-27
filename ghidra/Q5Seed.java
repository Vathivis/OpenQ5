// Seed the Thumb disassembler from the matching image's local atlas.
//@category Q5
import ghidra.app.script.GhidraScript;
import ghidra.program.model.data.ArrayDataType;
import ghidra.program.model.data.ByteDataType;
import ghidra.program.model.data.FloatDataType;
import ghidra.program.model.data.IntegerDataType;
import ghidra.program.model.data.UnsignedIntegerDataType;
import ghidra.program.model.symbol.SourceType;
import java.nio.file.Files;
import java.nio.file.Path;

public class Q5Seed extends GhidraScript {
	@Override
	protected void run() throws Exception {
		var args = getScriptArgs();
		var base = toAddr(Long.decode(args[0]));
		if (!base.equals(currentProgram.getMinAddress())) {
			throw new IllegalArgumentException("Wrong flash address");
		}
		var symbols = currentProgram.getSymbolTable();
		var stack = Integer.toUnsignedLong(getInt(base));
		var memory = currentProgram.getMemory();
		memory.getBlock(base).setWrite(false);
		if (base.getOffset() == 0x08007000L) {
			// Preserve the unresolved F103 prefix as data, even for incoming calls.
			createData(base.add(76 * 4), new ArrayDataType(ByteDataType.dataType,
				0x8000 - 76 * 4, 1));
		}
		var ram = Path.of(args[3]);
		long size = Files.size(ram);
		try (var stream = Files.newInputStream(ram)) {
			var data = memory.createInitializedBlock("Static_RAM", toAddr(0x20000000L),
				stream, size, monitor, false);
			data.setWrite(true);
			data.setExecute(false);
		}
		memory.createUninitializedBlock("Stack_area", toAddr(0x20000000L + size),
			stack - 0x20000000L - size, false);
		int count = 0;
		for (String row : Files.readAllLines(Path.of(args[1]))) {
			monitor.checkCancelled();
			var fields = row.split("\t");
			if (fields[0].equals("ram")) {
				var location = toAddr(Long.parseLong(fields[1]));
				if (!memory.getBlock(location).getName().equals("Static_RAM")) {
					throw new IllegalArgumentException("Invalid RAM address " + location);
				}
				var type = switch (fields[3]) {
					case "u8" -> ByteDataType.dataType;
					case "u32" -> UnsignedIntegerDataType.dataType;
					case "i32" -> IntegerDataType.dataType;
					case "f32" -> FloatDataType.dataType;
					case "label" -> null;
					default -> throw new IllegalArgumentException(row);
				};
				if (type != null) {
					createData(location, type);
				}
				createLabel(location, fields[2], true, SourceType.USER_DEFINED);
				continue;
			}
			var addr = base.add(Long.parseLong(fields[1]));
			if (fields[0].equals("case")) {
				symbols.createLabel(addr, "case_" + fields[2], SourceType.USER_DEFINED);
				continue;
			}
			if (getInstructionAt(addr) == null && !disassemble(addr)) {
				continue;
			}
			var function = getFunctionAt(addr);
			if (function == null && getFunctionContaining(addr) == null) {
				function = createFunction(addr, null);
			}
			if (function == null) {
				continue;
			}
			if (fields.length == 3) {
				function.setName(fields[2], SourceType.USER_DEFINED);
			}
			count++;
		}
		println("Q5 seeds accepted: " + count);
		Files.writeString(Path.of(args[2]), Integer.toString(count));
	}
}
