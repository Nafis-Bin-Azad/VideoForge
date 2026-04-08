/**
 * Runs `next build` with the Node version bundled in devDependencies (`node` package)
 * so production builds stay compatible when the system Node is too new for Next.js.
 */
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const bundledNode =
  process.platform === "win32"
    ? join(root, "node_modules", "node", "bin", "node.exe")
    : join(root, "node_modules", "node", "bin", "node");
const nextCli = join(root, "node_modules", "next", "dist", "bin", "next");

const nodeExe = existsSync(bundledNode) ? bundledNode : process.execPath;
const r = spawnSync(nodeExe, [nextCli, "build"], { stdio: "inherit", cwd: root });
process.exit(r.status ?? 1);
