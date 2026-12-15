import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

const root = new URL("../../", import.meta.url);
if (
  process.env.HUSKY !== "0" &&
  process.env.CI !== "true" &&
  process.env.RENDER !== "true" &&
  process.env.NODE_ENV !== "production" &&
  existsSync(new URL(".git", root))
) {
  const { default: husky } = await import("husky");
  process.chdir(fileURLToPath(root));
  const error = husky();
  if (error) {
    console.error(error);
    process.exitCode = 1;
  }
}
