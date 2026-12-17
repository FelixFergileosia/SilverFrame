// Builds the signed Windows installer and writes latest.json, the manifest the in-app updater
// reads from the GitHub release. Upload both files to the release tagged desktop-v<version>.
//
// Signing key: TAURI_SIGNING_PRIVATE_KEY (path or content), else ~/.tauri/silverframe-updater.key.

import { spawnSync } from "node:child_process";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const REPOSITORY = "FelixFergileosia/SilverFrame";
const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const { version } = JSON.parse(readFileSync(join(root, "src-tauri", "tauri.conf.json"), "utf8"));
const tag = "desktop-v" + version;

const env = { ...process.env };
if (!env.TAURI_SIGNING_PRIVATE_KEY) {
  const key = join(homedir(), ".tauri", "silverframe-updater.key");
  if (!existsSync(key)) {
    console.error(`No signing key: set TAURI_SIGNING_PRIVATE_KEY or create ${key}.`);
    process.exit(1);
  }
  env.TAURI_SIGNING_PRIVATE_KEY = key;
}
env.TAURI_SIGNING_PRIVATE_KEY_PASSWORD ??= ""; // the key is stored without a password

const build = spawnSync("npx tauri build", { cwd: root, env, stdio: "inherit", shell: true });
if (build.status !== 0) process.exit(build.status ?? 1);

const bundle = join(root, "src-tauri", "target", "release", "bundle", "nsis");
const installer = `SilverFrame_${version}_x64-setup.exe`;
const signature = join(bundle, installer + ".sig");
if (!existsSync(signature)) {
  console.error(`${signature} is missing; check bundle.createUpdaterArtifacts in tauri.conf.json.`);
  process.exit(1);
}

const manifest = {
  version,
  notes: `SilverFrame Desktop ${version}`,
  pub_date: new Date().toISOString(),
  platforms: {
    "windows-x86_64": {
      signature: readFileSync(signature, "utf8").trim(),
      url: `https://github.com/${REPOSITORY}/releases/download/${tag}/${installer}`,
    },
  },
};
writeFileSync(join(bundle, "latest.json"), JSON.stringify(manifest, null, 2) + "\n");

console.log(`\nUpload to the GitHub release ${tag} (not a prerelease):`);
console.log("  " + join(bundle, installer));
console.log("  " + join(bundle, "latest.json"));
