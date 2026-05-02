"""
Flask server exposing OBS WebSocket controls via a simple REST API.

Routes
------
GET  /status          → OBS connection + stream status
GET  /games           → Auto-detected Steam games + custom games from config
POST /stream/start    → Launch game, wait for window, switch scene, start stream
POST /stream/stop     → Stop stream; optionally close the game process
"""

import json
import os
import time
import youtube_manager
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

from flask import Flask, jsonify, request, redirect
from obsws_python.error import OBSSDKError

from obs_controller import OBSController
from game_launcher import (
    launch_steam_game,
    launch_custom_game,
    wait_for_game_window,
    is_game_running,
    close_game,
    ensure_pngtuber_running,
)
from steam_detector import get_installed_steam_games

# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------

CONFIG_PATH = Path(__file__).parent / "config.json"


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"config.json not found at {CONFIG_PATH}")
    with CONFIG_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


config = load_config()

obs_cfg = config["obs"]
SCENES: dict[str, str] = config.get("scenes", {})
GAMES_CONFIG: dict[str, dict] = config.get("games", {})
PNGTUBER_CONFIG: dict = config.get("pngtuber", {})

obs_password = os.environ.get("OBS_PASSWORD", obs_cfg.get("password"))

controller = OBSController(
    host=obs_cfg["host"],
    port=int(obs_cfg["port"]),
    password=obs_password,
)

# ---------------------------------------------------------------------------
# Flask app
# ---------------------------------------------------------------------------

app = Flask(__name__)


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _error(message: str, status_code: int = 400):
    """Return a JSON error response."""
    return jsonify({"success": False, "error": message}), status_code


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/status")
def status():
    """Return OBS connection + stream status."""
    try:
        obs_status = controller.get_status()
        return jsonify({"success": True, **obs_status})
    except Exception as exc:
        return _error(f"Unexpected error fetching status: {exc}", 500)


@app.get("/games")
def list_games():
    """
    Return all games — auto-detected Steam installs merged with custom
    entries from config.json.

    Each entry has at minimum: name, appid (Steam) or exe_path (custom),
    type ("steam" | "custom").
    """
    # Auto-detected Steam games
    steam_games: list[dict] = []
    try:
        steam_games = get_installed_steam_games()
    except Exception as exc:
        # Non-fatal: just log and continue
        app.logger.warning("Steam detection failed: %s", exc)

    # Custom games from config (may override / supplement steam games)
    custom_games: list[dict] = []
    for game_key, cfg in GAMES_CONFIG.items():
        entry = {"config_key": game_key, **cfg}
        custom_games.append(entry)

    return jsonify({
        "success": True,
        "steam": steam_games,
        "custom": custom_games,
    })


@app.post("/stream/start")
def stream_start():
    # Ensure OBS is running before doing anything
    exe_path = obs_cfg.get("exe_path")
    if exe_path and not controller.ensure_obs_running(exe_path):
        return _error("Failed to start OBS or connect to its WebSocket within 30 seconds.", 500)

    # Ensure PNGTuber Plus is running
    pn_path = PNGTUBER_CONFIG.get("exe_path")
    if pn_path and PNGTUBER_CONFIG.get("enabled", True):
        ensure_pngtuber_running(pn_path)

    body = request.get_json(silent=True) or {}
    game = body.get("game", "").strip().lower()

    if not game:
        return _error('Request body must include a "game" field.')

    title = body.get("title")
    if not title:
        title = f"Playing {game.title()} Live!"
        
    description = body.get("description", "")
    privacy = body.get("privacy", "public")

    # ------------------------------------------------------------------
    # 1. Game config lookup
    # ------------------------------------------------------------------
    game_cfg = GAMES_CONFIG.get(game)
    
    # Pre-load steam games mapping { "lowercase name": { name, appid, type } }
    steam_games = {g["name"].lower(): g for g in get_installed_steam_games()}

    # ------------------------------------------------------------------
    # 2. Launch the game
    # ------------------------------------------------------------------
    launched = False
    window_found = False
    exe_name = ""

    if game_cfg:
        game_type = game_cfg.get("type", "steam")
        process_name = game_cfg.get("process_name")
        window_title = game_cfg.get("window_title", game)
        exe_name = game_cfg.get("exe_name", "")

        # Only launch if not already running
        if process_name and is_game_running(process_name):
            print(f"[{game}] Game already running. Skipping launch.")
            launched = False
            window_found = True
        else:
            try:
                print(f"Launching {game}...")
                if game_type == "steam":
                    appid = game_cfg.get("appid")
                    if not appid:
                        return _error(f"Game '{game}' has type 'steam' but no appid in config.", 400)
                    launch_steam_game(appid)
                elif game_type == "custom":
                    exe_path = game_cfg.get("exe_path")
                    if not exe_path:
                        return _error(f"Game '{game}' has type 'custom' but no exe_path in config.", 400)
                    launch_custom_game(exe_path)
                else:
                    return _error(f"Unknown game type '{game_type}' for game '{game}'.", 400)
                
                launched = True
                
                # Wait 5 seconds for the game process to start
                print("Waiting 5 seconds for game process to start...")
                time.sleep(5)
                
            except Exception as exc:
                return _error(f"Failed to launch game '{game}': {exc}", 500)

            # ------------------------------------------------------------------
            # 3. Wait for the game window
            # ------------------------------------------------------------------
            print("Waiting for game window...")
            timeout = body.get("window_timeout", 60)
            window_found = wait_for_game_window(window_title, timeout=int(timeout))
            
            if window_found:
                print("Game window detected. Waiting 3 extra seconds for render...")
                time.sleep(3)
            else:
                print(f"Warning: Game window '{window_title}' was not detected within timeout.")
                
    elif game in steam_games:
        # Auto-launch Steam game not in config
        steam_game = steam_games[game]
        appid = steam_game["appid"]
        window_title = steam_game["name"]
        
        try:
            print(f"Auto-launching Steam game {steam_game['name']}...")
            launch_steam_game(appid)
            launched = True
            print("Waiting 5 seconds for game process to start...")
            time.sleep(5)
        except Exception as exc:
            return _error(f"Failed to auto-launch Steam game '{game}': {exc}", 500)
            
        print("Waiting for game window...")
        timeout = body.get("window_timeout", 60)
        window_found = wait_for_game_window(window_title, timeout=int(timeout))
        
        if window_found:
            print("Game window detected. Waiting 3 extra seconds for render...")
            time.sleep(3)
        else:
            print(f"Warning: Game window '{window_title}' was not detected within timeout.")

    # ------------------------------------------------------------------
    # 4. Resolve OBS scene name
    # ------------------------------------------------------------------
    scene_name = SCENES.get(game)
    if scene_name is None:
        scene_name = f"{game.title()} Scene"
        print(f"[{game}] Scene not found in config. Auto-generating: {scene_name}")
        
        try:
            controller.create_scene(scene_name)
        except Exception as exc:
            return _error(f"Failed to create scene '{scene_name}' in OBS: {exc}", 500)
            
        # Save to config.json
        SCENES[game] = scene_name
        config["scenes"] = SCENES
        try:
            with CONFIG_PATH.open("w", encoding="utf-8") as fh:
                json.dump(config, fh, indent=2)
            print("Saved new scene mapping to config.json.")
        except Exception as exc:
            print(f"Warning: Could not save config.json: {exc}")

    # ------------------------------------------------------------------
    # 5. Switch scene
    # ------------------------------------------------------------------
    try:
        if window_found or not game_cfg:
            print("Switching OBS scene and configuring sources...")
            
        scene_result = controller.setup_game_scene(scene_name, exe_name, PNGTUBER_CONFIG)
            
        print("Scene switched and configured. Waiting 2 seconds before starting stream...")
        time.sleep(2)
    except ValueError as exc:
        return _error(str(exc), 404)
    except OBSSDKError as exc:
        return _error(f"OBS error while switching scene: {exc}", 502)
    except Exception as exc:
        return _error(f"Cannot connect to OBS: {exc}", 503)

    # ------------------------------------------------------------------
    # 6. YouTube API: Create Broadcast
    # ------------------------------------------------------------------
    print("Creating YouTube broadcast...")
    try:
        # Use stream key from .env as fallback if needed, but create_broadcast typically returns one
        env_stream_key = os.environ.get("YOUTUBE_STREAM_KEY")
        
        yt_resp = youtube_manager.create_broadcast(title, description, privacy)
        stream_key = yt_resp.get("stream_key") or env_stream_key
        
        if not stream_key:
            return _error("No YouTube stream key found in API response or environment.", 500)
            
        print(f"Broadcast created! ID: {yt_resp['broadcast_id']}")
        
        # Inject Stream Key into OBS
        print("Checking OBS stream key...")
        obs_settings = controller.get_stream_service_settings()
        obs_stream_key = getattr(obs_settings, "stream_service_settings", {}).get("key", "") if hasattr(obs_settings, "stream_service_settings") else ""
        if not obs_stream_key and hasattr(obs_settings, "streamServiceSettings"):
            obs_stream_key = getattr(obs_settings, "streamServiceSettings", {}).get("key", "")
            
        if obs_stream_key != stream_key:
            print("OBS stream key differs from YouTube. Updating OBS...")
            if hasattr(obs_settings, "stream_service_settings"):
                new_settings = dict(obs_settings.stream_service_settings)
                service_type = obs_settings.stream_service_type
            else:
                new_settings = dict(obs_settings.streamServiceSettings)
                service_type = obs_settings.streamServiceType
                
            new_settings["key"] = stream_key
            controller.set_stream_service_settings(service_type, new_settings)
            print("OBS stream key updated. Waiting 2 seconds for settings to apply...")
            time.sleep(2)
        else:
            print("OBS stream key matches YouTube stream key. Skipping update.")
            
    except Exception as exc:
        return _error(f"Failed to create YouTube broadcast or configure OBS: {exc}", 500)
    # ------------------------------------------------------------------
    # 7. Start stream (OBS)
    # ------------------------------------------------------------------
    print("=== Step 1: Starting OBS Stream ===")
    try:
        controller.start_stream()
        print("OBS Stream started successfully.")
    except OBSSDKError as exc:
        print(f"OBS error while starting stream: {exc}")
        return _error(f"OBS error while starting stream: {exc}", 502)
    except Exception as exc:
        print(f"Cannot connect to OBS to start stream: {exc}")
        return _error(f"Cannot connect to OBS to start stream: {exc}", 503)

    # ------------------------------------------------------------------
    # 8. Start Broadcast (YouTube)
    # ------------------------------------------------------------------
    print("=== Step 2: Transitioning YouTube broadcast to live ===")
    start_resp = youtube_manager.start_broadcast(yt_resp["broadcast_id"])
    if not start_resp.get("success"):
        print(f"Warning: Could not transition YouTube broadcast to live: {start_resp.get('error')}")
        # Note: We purposely don't return 500 here since OBS is already streaming.

    return jsonify(
        {
            "success": True,
            "game": game,
            "game_launched": launched,
            "window_found": window_found,
            "scene": scene_name,
            "scene_switch": scene_result,
            "stream": {"success": True, "message": "Stream started successfully"}
        }
    )


@app.post("/stream/stop")
def stream_stop():
    """
    Stop stream and optionally close the game.

    Body (JSON, optional):
        {"close_game": true, "process_name": "Minecraft.exe"}
        OR
        {"close_game": true, "game": "minecraft"}   ← looks up process_name from config
    """
    body = request.get_json(silent=True) or {}

    # Stop the stream first
    try:
        result = controller.stop_stream()
    except OBSSDKError as exc:
        return _error(f"OBS error while stopping stream: {exc}", 502)
    except Exception as exc:
        return _error(f"Cannot connect to OBS: {exc}", 503)

    # Optionally kill the game process
    close_result: dict | None = None
    if body.get("close_game"):
        process_name: str | None = body.get("process_name")

        # Allow caller to just pass "game": "minecraft" and we resolve it
        if not process_name:
            game_key = body.get("game", "").strip().lower()
            game_cfg = GAMES_CONFIG.get(game_key, {})
            process_name = game_cfg.get("process_name")

        if process_name:
            try:
                close_result = close_game(process_name)
            except Exception as exc:
                close_result = {"error": str(exc)}
        else:
            close_result = {"error": "No process_name provided or found in config."}

    response: dict = {"success": True, "stream": result}
    if close_result is not None:
        response["game_closed"] = close_result

    return jsonify(response)


@app.get("/stream/status")
def stream_status_route():
    try:
        res = controller.get_status()
        return jsonify({"success": True, "status": res})
    except Exception as exc:
        return _error(str(exc), 500)


@app.route('/obs/stream-service', methods=['GET'])
def get_stream_service():
    try:
        response = controller.get_stream_service_settings()
        return jsonify({
            "success": True,
            "streamServiceType": response.stream_service_type,
            "streamServiceSettings": dict(response.stream_service_settings)
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})

@app.post("/youtube/reset-broadcast")
def reset_broadcast_route():
    try:
        if os.path.exists(youtube_manager.CURRENT_BROADCAST_FILE):
            os.remove(youtube_manager.CURRENT_BROADCAST_FILE)
            
        youtube = youtube_manager.get_authenticated_service()
        deleted = 0
        for status in ["active", "ready", "upcoming"]:
            try:
                resp = youtube.liveBroadcasts().list(
                    part="id",
                    mine=True,
                    broadcastStatus=status,
                    maxResults=50
                ).execute()
                for item in resp.get("items", []):
                    try:
                        youtube.liveBroadcasts().delete(id=item["id"]).execute()
                        deleted += 1
                    except Exception:
                        pass
            except Exception:
                pass
                    
        return jsonify({"success": True, "deleted": deleted, "message": f"Deleted {deleted} broadcasts and cleared cache."})
    except Exception as exc:
        return _error(str(exc), 500)

@app.get("/youtube/broadcasts")
def list_broadcasts_route():
    try:
        youtube = youtube_manager.get_authenticated_service()
        resp = youtube.liveBroadcasts().list(
            part="snippet,status",
            mine=True,
            broadcastType="all",
            maxResults=50
        ).execute()
        return jsonify({"success": True, "broadcasts": resp.get("items", [])})
    except Exception as exc:
        return _error(str(exc), 500)


@app.get("/find-exe")
def find_exe():
    """
    Search common installation folders for an executable containing the name.
    """
    name = request.args.get("name")
    if not name:
        return _error("Query parameter 'name' is required (e.g. ?name=PNGTuber)", 400)

    import os
    search_dirs = [
        os.environ.get("ProgramFiles", "C:/Program Files"),
        os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"),
        os.environ.get("LOCALAPPDATA", "C:/Users/Default/AppData/Local"),
        os.environ.get("APPDATA", "C:/Users/Default/AppData/Roaming"),
    ]
    
    try:
        from steam_detector import get_steam_libraries
        for lib in get_steam_libraries():
            common_path = os.path.join(lib, "steamapps", "common")
            if os.path.isdir(common_path):
                search_dirs.append(common_path)
    except Exception:
        pass

    found = []
    search_lower = name.lower()

    for base_dir in set(search_dirs):
        if not os.path.isdir(base_dir):
            continue
            
        for root, dirs, files in os.walk(base_dir):
            # Limit depth to keep it fast
            rel_path = os.path.relpath(root, base_dir)
            depth = 0 if rel_path == "." else rel_path.count(os.sep) + 1
            if depth >= 4:
                dirs.clear()
                
            for filename in files:
                if filename.lower().endswith(".exe") and search_lower in filename.lower():
                    found.append(os.path.join(root, filename).replace('\\', '/'))

    out_paths = found.copy()
    if len(out_paths) > 30:
        out_paths = out_paths[0:30]
        
    return jsonify({"success": True, "search": name, "paths": out_paths})


# ======================================================================
# API Routes - PNGTuber
# ======================================================================

@app.route('/pngtuber/position', methods=['POST'])
def set_pngtuber_position():
    try:
        body = request.json or {}
        new_pos = body.get("position")
        if not new_pos:
            return _error("Missing 'position' in request body.", 400)
            
        positions = PNGTUBER_CONFIG.get("positions", {})
        if new_pos not in positions:
            return _error(f"Invalid position. Available: {list(positions.keys())}", 400)
            
        scale = PNGTUBER_CONFIG.get("scale", 0.3)
        coords = positions[new_pos]
        res = controller.set_pngtuber_position(new_pos, coords, scale)
        if not res.get("success"):
            return _error(res.get("error", "Unknown OBS error"), 500)
            
        PNGTUBER_CONFIG["position"] = new_pos
        config["pngtuber"] = PNGTUBER_CONFIG
        try:
            with CONFIG_PATH.open("w", encoding="utf-8") as fh:
                json.dump(config, fh, indent=2)
        except Exception as e:
            print(f"Warning: Failed to save config.json: {e}")
            
        return jsonify({"success": True, "position": new_pos, "scene": res.get("scene")})
    except Exception as exc:
        return _error(str(exc), 500)

@app.route('/pngtuber/toggle', methods=['POST'])
def toggle_pngtuber():
    try:
        body = request.json or {}
        enabled = body.get("enabled")
        if enabled is None:
            return _error("Missing 'enabled' (boolean) in request body.", 400)
            
        res = controller.set_pngtuber_enabled(enabled)
        if not res.get("success"):
            return _error(res.get("error", "Unknown OBS error"), 500)
            
        PNGTUBER_CONFIG["enabled"] = enabled
        config["pngtuber"] = PNGTUBER_CONFIG
        try:
            with CONFIG_PATH.open("w", encoding="utf-8") as fh:
                json.dump(config, fh, indent=2)
        except Exception as e:
            print(f"Warning: Failed to save config.json: {e}")
            
        return jsonify({"success": True, "enabled": enabled, "scene": res.get("scene")})
    except Exception as exc:
        return _error(str(exc), 500)

@app.route('/pngtuber/status', methods=['GET'])
def get_pngtuber_status():
    return jsonify({
        "success": True,
        "enabled": PNGTUBER_CONFIG.get("enabled", True),
        "position": PNGTUBER_CONFIG.get("position", "bottom-left"),
        "available_positions": list(PNGTUBER_CONFIG.get("positions", {}).keys())
    })


# ======================================================================
# Test Dashboard
# ======================================================================
@app.get("/")
@app.get("/test")
def test_page():
    """Interactive HTML page to test all API routes."""
    html = """<!DOCTYPE html>
<html>
<head>
    <title>OBS API Test Dashboard</title>
    <style>
        body { font-family: -apple-system, system-ui, sans-serif; max-width: 800px; margin: 40px auto; background: #121212; color: #e0e0e0; }
        h1 { color: #fff; border-bottom: 1px solid #333; padding-bottom: 10px; }
        .card { background: #1e1e1e; padding: 20px; border-radius: 8px; margin-bottom: 20px; border: 1px solid #333; }
        button { background: #0078d4; color: white; border: none; padding: 10px 15px; border-radius: 4px; cursor: pointer; font-size: 14px; margin-right: 10px; }
        button:hover { background: #106ebe; }
        button.danger { background: #d13438; }
        button.danger:hover { background: #a80000; }
        select, input[type="checkbox"] { padding: 8px; border-radius: 4px; border: 1px solid #444; background: #2d2d2d; color: #fff; margin-right: 10px; }
        pre { background: #000; padding: 15px; border-radius: 6px; overflow-x: auto; color: #00ff00; border: 1px solid #333; min-height: 50px; }
        .controls { display: flex; align-items: center; gap: 10px; margin-bottom: 15px; }
    </style>
</head>
<body>
    <h1>OBS API Test Dashboard</h1>

    <div class="card">
        <h3>1. Status & Games</h3>
        <div class="controls">
            <button onclick="testStatus()">Get Status (/status)</button>
            <button onclick="loadGames()">Load Games (/games)</button>
        </div>
    </div>

    <div class="card">
        <h3>2. Stream Control</h3>
        <div class="controls">
            <select id="gameSelect">
                <option value="">-- Load games first --</option>
            </select>
            <label><input type="checkbox" id="timeoutCheck" checked> Wait for Window</label>
        </div>
        <div class="controls">
            <button onclick="startStream()">Start Stream</button>
            <button class="danger" onclick="stopStream(false)">Stop Stream</button>
            <button class="danger" onclick="stopStream(true)">Stop Stream + Close Game</button>
        </div>
    </div>

    <div class="card">
        <h3>API Response</h3>
        <pre id="output">Waiting for action...</pre>
    </div>

    <script>
        const output = document.getElementById('output');
        const gameSelect = document.getElementById('gameSelect');
        const timeoutCheck = document.getElementById('timeoutCheck');

        function log(data) {
            output.textContent = JSON.stringify(data, null, 2);
        }

        async function testStatus() {
            output.textContent = 'Fetching status...';
            try {
                const res = await fetch('/status');
                log(await res.json());
            } catch (err) { log({ error: err.message }); }
        }

        async function loadGames() {
            output.textContent = 'Loading games...';
            try {
                const res = await fetch('/games');
                const data = await res.json();
                
                gameSelect.innerHTML = '<option value="">-- Select a game --</option>';
                
                if (data.custom) {
                    const group = document.createElement('optgroup');
                    group.label = 'Custom / Configured';
                    data.custom.forEach(g => {
                        group.innerHTML += `<option value="${g.config_key}">${g.window_title || g.config_key}</option>`;
                    });
                    gameSelect.appendChild(group);
                }
                
                if (data.steam) {
                    const group = document.createElement('optgroup');
                    group.label = 'Steam (Auto-detected)';
                    data.steam.forEach(g => {
                        // Don't duplicate if it's already in custom
                        if (!data.custom.find(c => c.appid === g.appid)) {
                            group.innerHTML += `<option value="${g.name.toLowerCase()}">${g.name}</option>`;
                        }
                    });
                    gameSelect.appendChild(group);
                }
                
                log(data);
            } catch (err) { log({ error: err.message }); }
        }

        async function startStream() {
            const game = gameSelect.value;
            if (!game) return alert('Please select a game first!');
            
            output.textContent = `Starting stream for ${game} (this may take up to 60s while waiting for the window)...`;
            try {
                const payload = { game: game };
                if (!timeoutCheck.checked) payload.window_timeout = 0;
                
                const res = await fetch('/stream/start', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                log(await res.json());
            } catch (err) { log({ error: err.message }); }
        }

        async function stopStream(closeGame) {
            output.textContent = 'Stopping stream...';
            try {
                const payload = {};
                if (closeGame) {
                    const game = gameSelect.value;
                    if (!game) return alert('Please select the game you want to close!');
                    payload.close_game = true;
                    payload.game = game;
                    output.textContent = `Stopping stream and closing ${game}...`;
                }
                
                const res = await fetch('/stream/stop', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                log(await res.json());
            } catch (err) { log({ error: err.message }); }
        }

        // Auto-load games on startup
        loadGames();
    </script>
</body>
</html>"""
    return html


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    port = int(os.environ.get("FLASK_PORT", 5000))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    print(f"Starting OBS Flask server on http://localhost:{port}")
    app.run(host="0.0.0.0", port=port, debug=debug)
