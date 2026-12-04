// Disassembles and decompiles code at the comma-separated addresses in argument 0 into argument 1.
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.Instruction;
import java.io.PrintWriter;

public class DecompAt8051 extends GhidraScript {
    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        disassemble(toAddr(0));
        for (String a : args[0].split(",")) disassemble(toAddr(a));
        for (String a : args[0].split(",")) if (getFunctionAt(toAddr(a)) == null) createFunction(toAddr(a), null);
        DecompInterface decomp = new DecompInterface();
        decomp.openProgram(currentProgram);
        try (PrintWriter out = new PrintWriter(args[1])) {
            for (String a : args[0].split(",")) {
                Function f = getFunctionAt(toAddr(a));
                out.println("// ===== " + a);
                Instruction ins = getInstructionAt(toAddr(a));
                for (int i = 0; ins != null && i < 120; i++, ins = ins.getNext()) out.println("//   " + ins.getAddress() + "  " + ins);
                if (f != null) {
                    DecompileResults r = decomp.decompileFunction(f, 120, monitor);
                    out.println(r.decompileCompleted() ? r.getDecompiledFunction().getC() : "// FAILED: " + r.getErrorMessage());
                }
            }
        }
        decomp.dispose();
    }
}
