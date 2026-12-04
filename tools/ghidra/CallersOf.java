// Decompiles every function that references the external symbols named in argument 0 (comma list) into argument 1.
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.program.model.listing.Function;
import ghidra.program.model.symbol.Reference;
import ghidra.program.model.symbol.Symbol;
import java.io.PrintWriter;
import java.util.LinkedHashSet;
import java.util.Set;

public class CallersOf extends GhidraScript {
    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        DecompInterface decomp = new DecompInterface();
        decomp.openProgram(currentProgram);
        try (PrintWriter out = new PrintWriter(args[1])) {
            for (String name : args[0].split(",")) {
                Set<Function> callers = new LinkedHashSet<>();
                for (Symbol sym : currentProgram.getSymbolTable().getSymbols(name)) {
                    for (Reference ref : getReferencesTo(sym.getAddress())) {
                        Function f = getFunctionContaining(ref.getFromAddress());
                        if (f != null) callers.add(f);
                        for (Reference r2 : getReferencesTo(ref.getFromAddress())) {
                            Function f2 = getFunctionContaining(r2.getFromAddress());
                            if (f2 != null) callers.add(f2);
                        }
                    }
                }
                out.println("// ##### callers of " + name + ": " + callers.size());
                for (Function f : callers) {
                    DecompileResults r = decomp.decompileFunction(f, 180, monitor);
                    out.println("// ===== " + f.getName() + " @ " + f.getEntryPoint());
                    out.println(r.decompileCompleted() ? r.getDecompiledFunction().getC() : "// FAILED: " + r.getErrorMessage());
                }
            }
        }
        decomp.dispose();
    }
}
