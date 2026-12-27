// Execute the F103 file, survey guard and correction code in ARM p-code.
//@category Q5
import ghidra.app.script.GhidraScript;
import ghidra.pcode.emu.PcodeEmulator;
import ghidra.pcode.emu.PcodeThread;
import ghidra.pcode.exec.PcodeExecutorStatePiece.Reason;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;

public class Q5Check extends GhidraScript {
	private static final long BASE = 0x08007000L;
	private static final long EXIT = 0x0807ff00L;
	private static final long STACK = 0x2000f690L;
	private static final long VOLUME = 0x20009308L;
	private PcodeThread<byte[]> cpu;

	private byte[] word(long value) {
		return ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt((int)value).array();
	}

	private long read(String name) {
		var data = cpu.getState().getVar(currentProgram.getRegister(name), Reason.INSPECT);
		return Integer.toUnsignedLong(ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN).getInt());
	}

	private void write(String name, long value) {
		cpu.getState().setVar(currentProgram.getRegister(name), word(value));
	}

	private void copy(long address, byte[] data) {
		cpu.getState().setVar(toAddr(address), data.length, false, data);
	}

	private void require(boolean passed, String message) {
		if (!passed) throw new IllegalStateException(message);
	}

	private String execute(Path folder, long entry, int fail, String[] fields) throws Exception {
		var emulator = new PcodeEmulator(currentProgram.getLanguage());
		cpu = emulator.newThread();
		var reads = new ArrayList<String>();
		try {
			long start = BASE + 0x8000;
			copy(start, getBytes(toAddr(start), (int)(currentProgram.getMaxAddress().getOffset() - start + 1)));
			boolean disk = Files.exists(folder.resolve("volume"));
			if (disk) {
				copy(0x20000000L, new byte[65536]);
				copy(VOLUME, Files.readAllBytes(folder.resolve("volume")));
				copy(0x2000b3c8L, word(VOLUME));
			} else {
				var ram = Files.readAllBytes(folder.resolve("ram"));
				require(ram.length == 65536, "Bad fixture size");
				copy(0x20000000L, ram);
			}
			for (int i = 0; i <= 12; i++) write("r" + i, 0);
			for (int i = 4; i < fields.length; i++) write("r" + (i - 4), Long.decode(fields[i]));
			for (int i = 4; i <= 11; i++) write("r" + i, 0x11220000L + i);
			write("sp", STACK);
			write("lr", EXIT | 1);
			cpu.overrideCounter(toAddr(entry));
			cpu.overrideContextWithDefault();
			for (int steps = 0; steps < 100000; steps++) {
				long pc = cpu.getCounter().getOffset();
				if (pc == EXIT) {
					require(read("sp") == STACK, "Stack mismatch");
					for (int i = 4; i <= 11; i++)
						require(read("r" + i) == 0x11220000L + i, "Changed saved register");
					if (disk) {
						for (int i = 0; i < 2; i++) {
							var locks = cpu.getState().getVar(toAddr(0x2000b3a8L + 12*i), 4, false, Reason.INSPECT);
							require(Arrays.equals(locks, new byte[4]), "File left open");
						}
					}
					return read("r0") + "\t" + steps + "\t" + String.join(",", reads);
				}
				require(pc >= BASE + 0x8000 && pc < BASE + 0x73800, "Unexpected PC " + Long.toHexString(pc));
				switch ((int)(pc - BASE)) {
				case 0x29d56:
					require(disk, "Unexpected card read during arithmetic");
					int sector = (int)read("r2");
					long dest = read("r1");
					require(read("r0") == 1 && read("r3") == 1 &&
						dest >= 0x20000000L && dest <= 0x2000fe00L, "Bad disk request");
					reads.add(Integer.toString(sector));
					var data = Files.readAllBytes(folder.resolve(Integer.toString(sector)));
					require(data.length == 512, "Bad sector");
					if (sector != fail) copy(dest, data);
					write("r0", sector == fail ? 1 : 0);
					break;
				case 0x396d4: // Card initialization
				case 0x233ec: // Text output
				case 0x236a8: // Numeric output
					require(disk, "Unexpected output during arithmetic");
					write("r0", 0);
					break;
				default:
					cpu.stepInstruction();
					continue;
				}
				cpu.overrideCounter(toAddr(read("lr") & ~1L));
			}
			throw new IllegalStateException("Instruction limit at " + cpu.getCounter());
		} catch (Exception e) {
			throw new IllegalStateException("During " + folder + " at " + cpu.getCounter(), e);
		} finally {
			cpu = null;
		}
	}

	@Override
	protected void run() throws Exception {
		var args = getScriptArgs();
		var root = Path.of(args[0]);
		var rows = new ArrayList<String>();
		for (var line : Files.readAllLines(root.resolve("cases.tsv"))) {
			var fields = line.split("\t");
			var result = execute(root.resolve(fields[1]), Long.decode(fields[2]), Integer.parseInt(fields[3]), fields);
			println(fields[0] + " " + result);
			rows.add(fields[0] + "\t" + result);
		}
		Files.write(root.resolve("results.tsv"), rows);
	}
}
