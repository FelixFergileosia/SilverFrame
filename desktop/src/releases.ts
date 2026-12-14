const PROJECT = "FelixFergileosia/SilverFrame";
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
  let latest: { version: string; download: string } | null = null;

  for (const release of releases) {
    const version = release.tag_name.match(/^desktop-v(\d+\.\d+\.\d+)$/)?.[1];
    if (!version || release.draft || release.prerelease) continue;
    const file = "SilverFrame_" + version + "_x64-setup.exe";
    if (!release.assets.some((asset) => asset.name === file && asset.state === "uploaded")) continue;
    if (!latest || compareVersions(version, latest.version) > 0) {
      latest = { version, download: "/releases/download/" + release.tag_name + "/" + file };
    }
  }

  return {
    latest,
    updateAvailable: latest !== null && compareVersions(latest.version, installedVersion) > 0,
  };
}
