"""
steam_detector.py — Auto-detect installed Steam games on Windows.

Reads the Steam installation path from the Windows registry, parses all
Steam library folders, and returns a list of installed game dicts.
"""

import re
import winreg
from pathlib import Path


# ---------------------------------------------------------------------------
# Registry helpers
# ---------------------------------------------------------------------------

def _get_steam_install_path() -> str | None:
    """Return the Steam installation directory from the Windows registry."""
    key_path = r"SOFTWARE\WOW6432Node\Valve\Steam"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as key:
            value, _ = winreg.QueryValueEx(key, "InstallPath")
            return value
    except (FileNotFoundError, OSError):
        return None


# ---------------------------------------------------------------------------
# VDF parser (minimal — handles libraryfolders.vdf structure)
# ---------------------------------------------------------------------------

def _parse_vdf_paths(vdf_path: Path) -> list[str]:
    """
    Parse libraryfolders.vdf and return a list of library paths.

    The file format (post-2021) looks like:
        "libraryfolders"
        {
            "0"
            {
                "path"    "C:\\Program Files (x86)\\Steam"
                ...
            }
            "1"
            {
                "path"    "D:\\SteamLibrary"
                ...
            }
        }
    """
    paths: list[str] = []
    try:
        content = vdf_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return paths

    # Match every "path" key with its value
    for match in re.finditer(r'"path"\s+"([^"]+)"', content, re.IGNORECASE):
        raw = match.group(1)
        # VDF escapes backslashes as \\
        paths.append(raw.replace("\\\\", "\\"))

    return paths


# ---------------------------------------------------------------------------
# ACF manifest parser
# ---------------------------------------------------------------------------

def _parse_acf(acf_path: Path) -> dict | None:
    """
    Parse a single appmanifest_*.acf file and return {name, appid, type}.

    ACF files look like key-value pairs:
        "AppState"
        {
            "appid"    "440"
            "name"     "Team Fortress 2"
            ...
        }
    """
    try:
        content = acf_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    def _get(key: str) -> str | None:
        m = re.search(rf'"{re.escape(key)}"\s+"([^"]*)"', content, re.IGNORECASE)
        return m.group(1) if m else None

    appid = _get("appid")
    name = _get("name")

    if not appid or not name:
        return None

    return {
        "name": name,
        "appid": appid,
        "type": "steam",
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_installed_steam_games() -> list[dict]:
    """
    Return a list of installed Steam games.

    Each entry is a dict with keys:
        name   (str)  — display name
        appid  (str)  — Steam App ID
        type   (str)  — always "steam"

    Returns an empty list if Steam is not installed or no games are found.
    """
    install_path = _get_steam_install_path()
    if not install_path:
        return []

    steamapps_root = Path(install_path) / "steamapps"
    vdf_path = steamapps_root / "libraryfolders.vdf"

    # Collect all library folder paths (the default location is always first)
    library_paths: list[Path] = [steamapps_root]

    for extra_path in _parse_vdf_paths(vdf_path):
        extra_steamapps = Path(extra_path) / "steamapps"
        if extra_steamapps.is_dir() and extra_steamapps != steamapps_root:
            library_paths.append(extra_steamapps)

    # Scan manifests
    games: list[dict] = []
    seen_ids: set[str] = set()

    for lib in library_paths:
        if not lib.is_dir():
            continue
        for acf_file in lib.glob("appmanifest_*.acf"):
            game = _parse_acf(acf_file)
            if game and game["appid"] not in seen_ids:
                seen_ids.add(game["appid"])
                games.append(game)

    games.sort(key=lambda g: g["name"].lower())
    return games


if __name__ == "__main__":
    # Quick smoke-test
    found = get_installed_steam_games()
    print(f"Found {len(found)} Steam game(s):")
    for g in found:
        print(f"  [{g['appid']}] {g['name']}")
