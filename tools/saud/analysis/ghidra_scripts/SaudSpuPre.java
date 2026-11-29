// Copyright (c) 2026 Saud Hamad Alsuwailih
// SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
// SaudSpuPre.java -- SAUD pre-analysis options for SPU programs: find code not reached by direct flow.
// Aggressive Instruction Finder (disassembles undefined bytes that decode as plausible code) and Scalar Operand
// References (an ila/il immediate that equals a code address becomes a reference: function pointers, jump tables).
// @category SAUD
import ghidra.app.script.GhidraScript;
import java.util.*;
public class SaudSpuPre extends GhidraScript {
    @Override
    public void run() throws Exception {
        Map<String, String> opts = getCurrentAnalysisOptionsAndValues(currentProgram);
        for (String k : opts.keySet()) if (k.contains("Aggressive") || k.contains("Scalar") || k.contains("Switch") || k.contains("Function Start") || k.contains("Decompiler Switch")) println("OPT " + k + " = " + opts.get(k));
        for (String k : new String[]{"Aggressive Instruction Finder", "ELF Scalar Operand References", "Reference.Switch Table References", "Data Reference.Switch Table References"})
            if (opts.containsKey(k)) { setAnalysisOption(currentProgram, k, "true"); println("SET " + k + " = true"); }
    }
}
