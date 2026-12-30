#!/usr/bin/env python3
"""Generate obtainium.json (Obtainium / ObtainX import manifest) and README.md
directly from src/targets.json."""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from typing import Any

REPO_OWNER = "jaimehdd"
REPO_NAME = "morphe-auto-patcher"
REPO_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}"

DISPLAY_NAMES: dict[str, str] = {
    "youtube": "YouTube",
    "youtube-music": "YouTube Music",
    "reddit": "Reddit",
    "facebook": "Facebook",
    "messenger": "Messenger",
    "instagram": "Instagram",
    "tiktok": "TikTok",
    "photos": "Google Photos",
    "fotmob": "FotMob",
    "osmand": "OsmAnd",
    "adguard": "AdGuard",
    "brave": "Brave",
    "booking": "Booking.com",
    "windy": "Windy",
    "linkedin": "LinkedIn",
    "niagram": "Niagram",
}

VERSION_EXTRACT_REGEX = r"(\d[\w.-]+)"


def tag_prefix_for(target: dict[str, Any]) -> str:
    app_name = target["app_name"]
    variant = target.get("variant", "")
    if variant.startswith("hush"):
        return f"{app_name}-hush"
    return app_name


def release_regex_for(target: dict[str, Any]) -> str:
    prefix = tag_prefix_for(target)
    # Prevent ^youtube-.* from accidentally matching youtube-music-*
    if prefix == "youtube":
        return r"^youtube-[0-9].*"
    return f"^{prefix}-.*"


def installed_package_for(target: dict[str, Any]) -> str:
    """Package ID on the device, which differs from the stock one if a patch renames the app."""
    return target.get("installed_package", target["package"])


def build_obtainium_entry(target: dict[str, Any]) -> dict[str, Any]:
    tid = target["id"]
    name = DISPLAY_NAMES.get(tid, target["app_name"].replace("-", " ").title())
    omit_patch_ver = bool(target.get("omit_patch_version", False))
    use_ver_code = bool(target.get("use_version_code", False))
    rel_regex = release_regex_for(target)

    additional_settings = {
        "includePrereleases": False,
        "includeDrafts": False,
        "verifyLatestTag": False,
        "fallbackToOlderReleases": True,
        "filterReleaseTitlesByRegEx": rel_regex,
        "invertReleaseTitlesFilter": False,
        "filterReleaseNotesByRegEx": "",
        "invertReleaseNotesFilter": False,
        "sortMethodChoice": "date",
        "versionStringSource": "default",
        "versionExtractionRegEx": VERSION_EXTRACT_REGEX,
        "matchGroupToUse": "",
        "versionDetection": "auto" if omit_patch_ver else "pseudo",
        "apkFilterRegEx": "",
        "invertAPKFilter": False,
        "autoApkFilterByArch": True,
        "includeZips": False,
        "includeTarballs": False,
        "releaseDateAsVersion": False,
        "releaseTitleAsVersion": False,
        "extractVersionFromAssetName": False,
        "useVersionCodeAsOSVersion": use_ver_code,
    }

    return {
        "id": installed_package_for(target),
        "url": REPO_URL,
        "author": REPO_OWNER,
        "name": name,
        "preferredApkIndex": 0,
        "additionalSettings": json.dumps(additional_settings, separators=(",", ":")),
        "overrideSource": "GitHub",
        "allowIdChange": True,
        "categories": ["Morphe"],
    }


def obtainium_deeplink(entry: dict[str, Any]) -> str:
    # Compact single-app payload for obtainium://app/<encoded-json>
    compact = {
        "id": entry["id"],
        "url": entry["url"],
        "author": entry["author"],
        "name": entry["name"],
        "additionalSettings": entry["additionalSettings"],
        "overrideSource": entry["overrideSource"],
    }
    encoded = urllib.parse.quote(json.dumps(compact, separators=(",", ":")), safe="")
    return f"https://apps.obtainium.imranr.dev/redirect?r=obtainium://app/{encoded}"


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    manifest = json.loads((root / "src" / "targets.json").read_text(encoding="utf-8"))
    targets: list[dict[str, Any]] = manifest.get("targets", [])

    entries = [build_obtainium_entry(t) for t in targets]

    obtainium_export = {
        "schemaVersion": 2,
        "apps": entries,
    }
    (root / "obtainium.json").write_text(
        json.dumps(obtainium_export, indent=2) + "\n", encoding="utf-8"
    )

    lines: list[str] = [
        "# Morphe Auto Patcher",
        "",
        "Automated Android application patching pipeline powered by the **Morphe** engine and community patch collections.",
        "",
        "## Obtainium / ObtainX Setup",
        "",
        "You can track and auto-update all patched apps in **Obtainium** or **ObtainX** in two ways:",
        "",
        "1. **Bulk Import (Recommended):** Download [`obtainium.json`](./obtainium.json) (raw: `https://raw.githubusercontent.com/jaimehdd/morphe-auto-patcher/main/obtainium.json`) and import it via **Import/Export → Obtainium Import** (ObtainX supports selective import so you can pick only the apps you want).",
        "2. **Single-App Quick Add:** Tap **Add** in the table below on your Android device to open the pre-configured app directly in Obtainium / ObtainX.",
        "",
        "### App Manifest",
        "",
        "| App | Package ID | Patch Source(s) | Release Title RegEx | Version Extract RegEx | Obtainium / ObtainX |",
        "| :--- | :--- | :--- | :--- | :--- | :---: |",
    ]

    for target, entry in zip(targets, entries):
        name = entry["name"]
        pkg = f"`{installed_package_for(target)}`"
        sources_md = " + ".join(
            f"[{s['name']}](https://github.com/{s['repo']}/releases)"
            for s in target.get("sources", [])
        )
        rel_re = f"`{release_regex_for(target)}`"
        ver_re = f"`{VERSION_EXTRACT_REGEX}`"
        link = obtainium_deeplink(entry)
        lines.append(
            f"| **{name}** | {pkg} | {sources_md} | {rel_re} | {ver_re} | [Add]({link}) |"
        )

    lines.extend(
        [
            "",
            "> **Note:** `README.md` and `obtainium.json` are generated from [`src/targets.json`](./src/targets.json). Run `python3 src/etc/gen_obtainium.py` to regenerate after adding or modifying targets.",
            "",
        ]
    )

    (root / "README.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"[+] Generated obtainium.json and README.md for {len(entries)} targets.")


if __name__ == "__main__":
    main()
