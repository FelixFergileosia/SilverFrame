import { Channel, invoke } from "@tauri-apps/api/core";

const PROJECT = "FelixFergileosia/SilverFrame"; // also REPOSITORY in src-tauri/src/lib.rs
export const REPOSITORY = "https://github.com/" + PROJECT;

type Release = {
  tag_name: string;
  draft: boolean;
  prerelease: boolean;
  assets: { name: string; state: string }[];
};

function compareVersions(left: string, right: string) {
  const current = right.split(".").map(Number);
  const incoming = left.split(".").map(Number);
  for (let index = 0; index < current.length; index++) {
    const difference = incoming[index] - current[index];
    if (difference) return difference;
  }
  return 0;
}

export async function checkDesktopRelease(installedVersion: string) {
  const response = await fetch("https://api.github.com/repos/" + PROJECT + "/releases?per_page=100", {
    signal: AbortSignal.timeout(8000),
  });
  if (!response.ok) throw new Error("GitHub HTTP " + response.status);
  const releases: Release[] = await response.json();
  let latest: { version: string; tag: string; download: string; installable: boolean } | null = null;

  for (const release of releases) {
    const version = release.tag_name.match(/^desktop-v(\d+\.\d+\.\d+)$/)?.[1];
    if (!version || release.draft || release.prerelease) continue;
    const file = "SilverFrame_" + version + "_x64-setup.exe";
    if (!release.assets.some((asset) => asset.name === file && asset.state === "uploaded")) continue;
    if (!latest || compareVersions(version, latest.version) > 0) {
      latest = {
        version,
        tag: release.tag_name,
        download: "/releases/download/" + release.tag_name + "/" + file,
        // Releases from 0.1.2 on carry a signed update manifest; older ones only the installer.
        installable: release.assets.some((asset) => asset.name === "latest.json" && asset.state === "uploaded"),
      };
    }
  }

  return {
    latest,
    updateAvailable: latest !== null && compareVersions(latest.version, installedVersion) > 0,
  };
}

export type Download = { received: number; total: number | null };

/** Downloads, verifies, and runs the installer of a desktop release; the app restarts into it. */
export async function installDesktopUpdate(tag: string, onProgress: (download: Download) => void) {
  const progress = new Channel<Download>();
  progress.onmessage = onProgress;
  await invoke("install_update", { tag, progress });
}
