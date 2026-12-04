// Decompiles the functions containing the comma-separated addresses in argument 0 into argument 1.
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.program.model.listing.Function;
import java.io.PrintWriter;

public class DecompileAt extends GhidraScript {
    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        DecompInterface decomp = new DecompInterface();
        decomp.openProgram(currentProgram);
        try (PrintWriter out = new PrintWriter(args[1])) {
            for (String a : args[0].split(",")) {
                Function f = getFunctionContaining(toAddr(a.trim()));
                if (f == null) {
                    out.println("// ===== no function at " + a);
                    continue;
                }
                DecompileResults r = decomp.decompileFunction(f, 120, monitor);
                out.println("// ===== " + f.getName() + " @ " + f.getEntryPoint());
                out.println(r.decompileCompleted() ? r.getDecompiledFunction().getC() : "// FAILED: " + r.getErrorMessage());
            }
        }
        decomp.dispose();
    }
}
