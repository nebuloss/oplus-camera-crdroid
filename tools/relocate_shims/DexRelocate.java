import com.android.tools.smali.dexlib2.Opcodes;
import com.android.tools.smali.dexlib2.dexbacked.DexBackedDexFile;
import com.android.tools.smali.dexlib2.iface.ClassDef;
import com.android.tools.smali.dexlib2.iface.DexFile;
import com.android.tools.smali.dexlib2.rewriter.DexRewriter;
import com.android.tools.smali.dexlib2.rewriter.Rewriter;
import com.android.tools.smali.dexlib2.rewriter.RewriterModule;
import com.android.tools.smali.dexlib2.rewriter.Rewriters;
import com.android.tools.smali.dexlib2.writer.io.FileDataStore;
import com.android.tools.smali.dexlib2.writer.pool.DexPool;

import java.io.BufferedInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Rename class types inside a dex file.
 *
 * Usage: DexRelocate <map file> <in.dex> <out.dex>
 * The map file has one "Lold/Name; Lnew/Name;" pair per line. Every reference to an
 * old type (class definitions, fields, methods, signatures of references, array element
 * types) is rewritten. Strings are left alone. Exit status 3 means nothing referenced
 * a mapped type and no output was written.
 */
public class DexRelocate {
    public static void main(String[] args) throws Exception {
        if (args.length != 3) {
            System.err.println("usage: DexRelocate <map> <in.dex> <out.dex>");
            System.exit(2);
        }
        Map<String, String> map = new HashMap<>();
        List<String> lines = Files.readAllLines(Paths.get(args[0]));
        for (String line : lines) {
            line = line.trim();
            if (line.isEmpty() || line.startsWith("#")) continue;
            String[] p = line.split("\\s+");
            map.put(p[0], p[1]);
        }

        DexBackedDexFile in;
        try (BufferedInputStream is = new BufferedInputStream(new FileInputStream(args[1]))) {
            in = DexBackedDexFile.fromInputStream(null, is);
        }
        Opcodes opcodes = in.getOpcodes();
        AtomicInteger hits = new AtomicInteger();

        DexRewriter rewriter = new DexRewriter(new RewriterModule() {
            @Override
            public Rewriter<String> getTypeRewriter(Rewriters rewriters) {
                return value -> {
                    int dims = 0;
                    while (dims < value.length() && value.charAt(dims) == '[') dims++;
                    String elem = value.substring(dims);
                    String repl = map.get(elem);
                    if (repl == null) return value;
                    hits.incrementAndGet();
                    return value.substring(0, dims) + repl;
                };
            }
        });
        DexFile out = rewriter.getDexFileRewriter().rewrite(in);

        DexPool pool = new DexPool(opcodes);
        for (ClassDef cd : out.getClasses()) pool.internClass(cd);
        // Interning walks every class, so the hit count is complete only after this loop.
        if (hits.get() == 0) {
            System.out.println(args[1] + ": no references");
            System.exit(3);
        }
        pool.writeTo(new FileDataStore(new File(args[2])));
        System.out.println(args[1] + ": " + hits.get() + " type references rewritten");
    }
}
