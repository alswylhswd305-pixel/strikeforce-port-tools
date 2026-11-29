// Copyright (c) 2026 Saud Hamad Alsuwailih
// SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
// SaudSpuDump.java -- SAUD: dump Ghidra's independent view of an SPU program (GhidraSPU module, SPU:BE:32:default)
// after auto-analysis: every function entry, every instruction address Ghidra disassembled, and every computed-branch
// target it resolved (switch tables / references from indirect branches). Output: JSON at the path given as script arg.
// Used by sfauto/tools/sf_ghidra_spu.py to cross-check spu_lifter's function list (missed entries = interpreter hand-offs).
// @category SAUD
import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.*;
import ghidra.program.model.address.*;
import ghidra.program.model.symbol.*;
import java.io.*;
import java.util.*;

public class SaudSpuDump extends GhidraScript {
    @Override
    public void run() throws Exception {
        String out = getScriptArgs()[0].replace("{name}", currentProgram.getName());
        StringBuilder sb = new StringBuilder();
        sb.append("{\"program\":\"").append(currentProgram.getName()).append("\",\"functions\":[");
        boolean first = true;
        for (Function f : currentProgram.getFunctionManager().getFunctions(true)) {
            if (!first) sb.append(','); first = false;
            sb.append("[").append(f.getEntryPoint().getOffset()).append(',').append(f.getBody().getMaxAddress().getOffset() + 1).append(']');
        }
        sb.append("],\"code_ranges\":[");
        first = true;
        InstructionIterator it = currentProgram.getListing().getInstructions(true);
        long start = -1, prev = -1;
        List<long[]> ranges = new ArrayList<>();
        while (it.hasNext()) {
            Instruction ins = it.next(); long a = ins.getAddress().getOffset();
            if (start < 0) { start = a; }
            else if (a != prev + 4) { ranges.add(new long[]{start, prev + 4}); start = a; }
            prev = a;
        }
        if (start >= 0) ranges.add(new long[]{start, prev + 4});
        for (long[] r : ranges) { if (!first) sb.append(','); first = false; sb.append('[').append(r[0]).append(',').append(r[1]).append(']'); }
        sb.append("],\"computed_targets\":[");
        first = true;
        it = currentProgram.getListing().getInstructions(true);
        while (it.hasNext()) {
            Instruction ins = it.next();
            if (!ins.getFlowType().isComputed()) continue;
            for (Reference r : ins.getReferencesFrom()) {
                if (!r.getReferenceType().isFlow()) continue;
                if (!first) sb.append(','); first = false;
                sb.append('[').append(ins.getAddress().getOffset()).append(',').append(r.getToAddress().getOffset()).append(']');
            }
        }
        sb.append("]}");
        try (Writer w = new OutputStreamWriter(new FileOutputStream(out), "UTF-8")) { w.write(sb.toString()); }
        println("SAUD dump written: " + out);
    }
}
