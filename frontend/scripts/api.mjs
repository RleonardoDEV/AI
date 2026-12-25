// Regenera `src/api/schema.d.ts` a partir del contrato que publica el backend.
// Con `--check` solo comprueba que está al día, para la integración continua.
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const target = join(root, "src/api/schema.d.ts");
const python = process.env.PYTHON ?? join(root, "../backend/.venv/bin/python");
const work = mkdtempSync(join(tmpdir(), "atalaya-api-"));

try {
  const contract = join(work, "openapi.json");
  writeFileSync(
    contract,
    execFileSync(python, ["-m", "app.dev.openapi"], { cwd: join(root, "../backend"), maxBuffer: 1 << 26 }),
  );
  const output = join(work, "schema.d.ts");
  // El generador todavía necesita la API de TypeScript 5, que no es la del proyecto.
  execFileSync(
    "npx",
    ["-y", "-p", "openapi-typescript@7.13.0", "-p", "typescript@5.9", "openapi-typescript", contract].concat([
      "-o",
      output,
      "--root-types",
      "--root-types-no-schema-prefix",
      // Lo que tiene valor de fábrica se puede callar al enviar.
      "--default-non-nullable=false",
    ]),
    { stdio: ["ignore", "ignore", "inherit"], cwd: work },
  );
  const types = readFileSync(output, "utf8");
  if (process.argv.includes("--check")) {
    if (types !== readFileSync(target, "utf8")) {
      console.error("Los tipos de la API no están al día. Ejecuta `npm run api`.");
      process.exitCode = 1;
    }
  } else {
    writeFileSync(target, types);
  }
} finally {
  rmSync(work, { recursive: true, force: true });
}
