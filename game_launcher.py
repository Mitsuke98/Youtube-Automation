"""
game_launcher.py — Launch, monitor, and close games.

Functions
---------
launch_steam_game(appid)
    Open a Steam game via the steam://rungameid/ protocol.

launch_custom_game(exe_path)
    Launch an arbitrary executable with subprocess.

wait_for_game_window(window_title, timeout=60)
    Poll every 2 seconds until a window whose title contains *window_title*
    appears, or the timeout is reached.

is_game_running(process_name)
    Return True if a process with the given name is currently running.

close_game(process_name)
    Kill every process matching *process_name*.
"""

import os
import subprocess
import time
from typing import Optional

import psutil
import pygetwindow as gw


# ---------------------------------------------------------------------------
# Launch helpers
# ---------------------------------------------------------------------------

def launch_steam_game(appid: str | int) -> None:
    """
    Launch a Steam game by its App ID using the steam:// URI protocol.

    Args:
        appid: The numeric Steam App ID (e.g. 1672970 for Minecraft: Java).
    """
    uri = f"steam://rungameid/{appid}"
    os.startfile(uri)


def launch_custom_game(exe_path: str) -> subprocess.Popen:
    """
    Launch a game (or any executable) via subprocess.Popen.

    Args:
        exe_path: Full path to the game executable.

    Returns:
        The Popen handle (not waited on — the process runs independently).
    """
    return subprocess.Popen(
        [exe_path],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
    )


# ---------------------------------------------------------------------------
# Window / process helpers
# ---------------------------------------------------------------------------

def wait_for_game_window(window_title: str, timeout: int = 60) -> bool:
    """
    Poll every 2 seconds until a window whose title contains *window_title*
    is found, or the *timeout* (in seconds) is reached.

    Args:
        window_title: Substring to search for in window titles (case-insensitive).
        timeout:      Maximum number of seconds to wait.

    Returns:
        True if the window appeared within the timeout, False otherwise.
    """
    deadline = time.time() + timeout
    search = window_title.lower()

    while time.time() < deadline:
        try:
            windows = gw.getAllTitles()
            if any(search in title.lower() for title in windows if title):
                return True
        except Exception:
            pass  # pygetwindow can raise on some edge cases — keep polling
        time.sleep(2)

    return False


def is_game_running(process_name: str) -> bool:
    """
    Return True if at least one process with *process_name* is running.

    Args:
        process_name: Executable name, e.g. "Minecraft.exe" (case-insensitive).
    """
    search = process_name.lower()
    for proc in psutil.process_iter(["name"]):
        try:
            if proc.info["name"] and proc.info["name"].lower() == search:
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return False


def close_game(process_name: str) -> dict:
    """
    Kill all processes matching *process_name*.

    Args:
        process_name: Executable name, e.g. "Minecraft.exe" (case-insensitive).

    Returns:
        A dict with keys:
            killed  (int)  — number of processes that were terminated
            errors  (list) — any error messages encountered
    """
    search = process_name.lower()
    killed = 0
    errors: list[str] = []

    for proc in psutil.process_iter(["name", "pid"]):
        try:
            if proc.info["name"] and proc.info["name"].lower() == search:
                proc.kill()
                proc.wait(timeout=5)
                killed += 1
        except psutil.NoSuchProcess:
            pass  # already gone — count as success
        except psutil.AccessDenied as exc:
            errors.append(f"PID {proc.pid}: access denied — {exc}")
        except Exception as exc:
            errors.append(f"PID {proc.pid}: {exc}")

    return {"killed": killed, "errors": errors}

def ensure_pngtuber_running(exe_path: str) -> bool:
    """Check if PNGTuber Plus is running and launch it if not."""
    if not exe_path:
        return False
        
    is_running = False
    for p in psutil.process_iter(['name']):
        name = p.info.get('name')
        if name and name.lower() in ("pngtuberplus.exe", "pngtuber plus.exe"):
            is_running = True
            break
            
    if not is_running:
        print(f"PNGTuber Plus not running. Launching from {exe_path}...")
        try:
            exe_dir = os.path.dirname(exe_path)
            subprocess.Popen([exe_path], cwd=exe_dir, shell=False)
            time.sleep(3)
            return True
        except Exception as e:
            print(f"Failed to launch PNGTuber Plus: {e}")
            return False
            
    return True
