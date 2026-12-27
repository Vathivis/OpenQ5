// Export the local decompiler's output and account for failures.
//@category Q5
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.DecompInterface;
import ghidra.program.model.symbol.SourceType;
import java.nio.file.Files;
import java.nio.file.Path;

public class Q5Export extends GhidraScript {
	@Override
	protected void run() throws Exception {
		var dir = Path.of(getScriptArgs()[0]);
		var base = currentProgram.getMinAddress();
		var ram = new StringBuilder();
		// Analysis discovers some entry points after the initial seed pass.
		for (String row : Files.readAllLines(dir.resolve("seeds.tsv"))) {
			String[] fields = row.split("\t");
			if (fields[0].equals("ram")) {
				var location = toAddr(Long.parseLong(fields[1]));
				var label = currentProgram.getSymbolTable().getPrimarySymbol(location);
				if (label == null || !label.getName().equals(fields[2])) {
					throw new IllegalStateException("Missing RAM label " + fields[2]);
				}
				if (!fields[3].equals("label")) {
					var data = getDataAt(location);
					if (data == null || data.getLength() != (fields[3].equals("u8") ? 1 : 4)) {
						throw new IllegalStateException("Wrong RAM field size " + fields[2]);
					}
				}
				ram.append(location.getOffset()).append('\t').append(label.getName())
					.append('\t').append(fields[3]).append('\n');
			}
			if (fields.length == 3 && fields[0].equals("fn")) {
				var f = getFunctionAt(base.add(Long.parseLong(fields[1])));
				if (f != null && !f.getName().equals(fields[2])) {
					f.setName(fields[2], SourceType.USER_DEFINED);
				}
			}
		}
		Files.writeString(dir.resolve("ram.tsv"), ram.toString());
		var api = new DecompInterface();
		int total = 0, recovered = 0, line = 1;
		try (var out = Files.newBufferedWriter(dir.resolve("firmware.c"));
				var index = Files.newBufferedWriter(dir.resolve("functions.tsv"))) {
			api.toggleSyntaxTree(false);
			if (!api.openProgram(currentProgram)) {
				throw new IllegalStateException(api.getLastMessage());
			}
			index.write("offset\taddress\tname\tline\tstatus\n");
			for (var f : currentProgram.getFunctionManager().getFunctions(true)) {
				monitor.checkCancelled();
				var address = f.getEntryPoint();
				if (f.isExternal() || !currentProgram.getMemory().getBlock(address).isInitialized()) {
					continue;
				}
				var result = api.decompileFunction(f, 30, monitor);
				var code = result.getDecompiledFunction();
				var ok = result.decompileCompleted() && code != null && !code.getC().isBlank();
				var status = ok ? "ok" : "failed " + result.getErrorMessage().replaceAll("\\s+", " ");
				index.write(String.format("0x%x\t%s\t%s\t%d\t%s\n",
					address.subtract(base), address, f.getName(), line, status));
				String entry = "// " + address + " " + f.getName() + "\n" +
					(ok ? code.getC() : "// " + status) + "\n\n";
				out.write(entry);
				line += (int)entry.chars().filter(c -> c == '\n').count();
				total++;
				if (ok) recovered++;
			}
		} finally {
			api.dispose();
		}
		println("Q5 decompiled: " + recovered + "/" + total);
		Files.writeString(dir.resolve("complete"), recovered + "/" + total);
	}
}
