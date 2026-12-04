import com.sun.source.tree.CompilationUnitTree;
import com.sun.source.tree.MethodTree;
import com.sun.source.util.JavacTask;
import com.sun.source.util.TreePathScanner;
import com.sun.source.util.Trees;
import javax.tools.ToolProvider;
import javax.tools.Diagnostic;
import javax.tools.DiagnosticCollector;
import javax.tools.JavaFileObject;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.List;

class ResearchJavaInventory {
    public static void main(String[] args) throws Exception {
        var root = Path.of(args[0]).toAbsolutePath().normalize();
        var compiler = ToolProvider.getSystemJavaCompiler();
        try (var files = compiler.getStandardFileManager(null, null, java.nio.charset.StandardCharsets.UTF_8)) {
            var paths = Arrays.stream(args).skip(1).map(Path::of).toList();
            var diagnostics = new DiagnosticCollector<JavaFileObject>();
            var task = (JavacTask) compiler.getTask(null, files, diagnostics, List.of("-proc:none"), null,
                    files.getJavaFileObjectsFromPaths(paths));
            var positions = Trees.instance(task).getSourcePositions();
            for (CompilationUnitTree unit : task.parse()) {
                var file = root.relativize(Path.of(unit.getSourceFile().toUri()));
                new TreePathScanner<Void, Void>() {
                    @Override
                    public Void visitMethod(MethodTree method, Void ignored) {
                        // Javac uses <init> for constructor declarations.
                        if (method.getReturnType() != null) {
                            long start = positions.getStartPosition(unit, method);
                            System.out.printf("%s\t%d\t%s%n", file, unit.getLineMap().getLineNumber(start),
                                    method.getName());
                        }
                        return super.visitMethod(method, ignored);
                    }
                }.scan(unit, null);
            }
            for (var item : diagnostics.getDiagnostics()) {
                if (item.getKind() == Diagnostic.Kind.ERROR && item.getSource() != null) {
                    var file = root.relativize(Path.of(item.getSource().toUri()));
                    System.err.printf("REFERENCE_ERROR\t%s\t%d\t%s%n", file, item.getLineNumber(), item.getCode());
                } else if (item.getKind() == Diagnostic.Kind.ERROR) {
                    throw new IllegalStateException(item.toString());
                }
            }
        }
    }
}
