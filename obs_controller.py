"""
OBS WebSocket controller using obsws-python (OBS WebSocket protocol v5).
"""

import obsws_python as obs
from obsws_python.error import OBSSDKError


class OBSController:
    def __init__(self, host: str, port: int, password: str):
        self.host = host
        self.port = port
        self.password = password
        self._client: obs.ReqClient | None = None

    # ------------------------------------------------------------------
    # Connection helpers
    # ------------------------------------------------------------------

    def _connect(self) -> obs.ReqClient:
        """Return a connected ReqClient, (re)creating it if necessary."""
        if self._client is None:
            self._client = obs.ReqClient(
                host=self.host,
                port=self.port,
                password=self.password,
                timeout=5,
            )
        return self._client

    def disconnect(self) -> None:
        """Cleanly close the WebSocket connection."""
        if self._client is not None:
            try:
                self._client.disconnect()
            except Exception:
                pass
            finally:
                self._client = None

    def is_connected(self) -> bool:
        """Return True if we can successfully reach OBS."""
        try:
            client = self._connect()
            client.get_version()          # lightweight health-check request
            return True
        except Exception:
            self._client = None           # reset so next call reattempts
            return False

    def ensure_obs_running(self, exe_path: str) -> bool:
        """
        Ensure OBS Studio is running. If not, launch it and wait for WebSocket.
        Returns True if connected, False if timeout.
        """
        import psutil
        import subprocess
        import time
        import os

        if not exe_path:
            print("No OBS exe_path provided in config.")
            return False

        exe_name = os.path.basename(exe_path)
        
        # 1. Check if it's already running
        is_running = False
        for p in psutil.process_iter(['name']):
            if p.info['name'] and p.info['name'].lower() == exe_name.lower():
                is_running = True
                break
                
        # 2. Launch if not running
        if not is_running:
            print(f"OBS not running. Launching from {exe_path}...")
            try:
                # OBS requires its working directory to be set properly
                obs_dir = os.path.dirname(exe_path)
                subprocess.Popen([exe_path], cwd=obs_dir, shell=False)
            except Exception as e:
                print(f"Failed to launch OBS: {e}")
                return False
                
        # 3. Wait up to 30 seconds for WebSocket
        print("Waiting for OBS WebSocket to initialize...")
        start_time = time.time()
        while time.time() - start_time < 30:
            if self.is_connected():
                print("Connected to OBS WebSocket!")
                return True
            time.sleep(2)
            
        print("Timed out waiting for OBS WebSocket.")
        return False

    # ------------------------------------------------------------------
    # Scene control
    # ------------------------------------------------------------------

    def set_scene(self, scene_name: str) -> dict:
        """
        Switch the current program scene.

        Returns a dict with ``success`` and optional ``error`` keys.
        Raises ``ValueError`` if the scene does not exist in OBS.
        """
        client = self._connect()

        # Verify the scene exists first
        scenes_resp = client.get_scene_list()
        available = [s["sceneName"] for s in scenes_resp.scenes]
        if scene_name not in available:
            raise ValueError(
                f"Scene '{scene_name}' not found in OBS. "
                f"Available scenes: {available}"
            )

        client.set_current_program_scene(scene_name)
        return {"success": True, "scene": scene_name}

    def create_scene(self, scene_name: str) -> dict:
        """Create a scene if it doesn't already exist."""
        client = self._connect()
        scenes_resp = client.get_scene_list()
        
        available = []
        for s in getattr(scenes_resp, "scenes", []):
            if isinstance(s, dict):
                available.append(s.get("sceneName", ""))
            else:
                available.append(getattr(s, "sceneName", ""))
                
        if scene_name not in available:
            client.create_scene(scene_name)
            
        return {"success": True, "scene": scene_name, "created": scene_name not in available}

    def setup_game_scene(self, scene_name: str, exe_name: str, pngtuber_cfg: dict | None = None) -> dict:
        """
        Switch to the given scene and configure the Game Capture, Desktop Audio, Mic sources, and PNGTuber overlay.
        """
        client = self._connect()
        self.set_scene(scene_name)

        # Get existing scene items and their IDs
        try:
            items_resp = client.get_scene_item_list(scene_name)
            existing_sources = {}
            for s in getattr(items_resp, "scene_items", []):
                if isinstance(s, dict):
                    existing_sources[s.get("sourceName", s.get("source_name", ""))] = s.get("sceneItemId", s.get("scene_item_id"))
                else:
                    existing_sources[getattr(s, "sourceName", getattr(s, "source_name", ""))] = getattr(s, "sceneItemId", getattr(s, "scene_item_id", None))
        except Exception as e:
            print(f"Failed to get scene item list: {e}")
            existing_sources = {}

        is_chatting = "chatting" in scene_name.lower()

        # --------------------------------------------------------------
        # 1. Main Visual Source (Game Capture OR Fullscreen PNGTuber)
        # --------------------------------------------------------------
        if not is_chatting:
            # Game Capture for Games
            gc_settings = {"capture_mode": "window", "window": exe_name} if exe_name else {"capture_mode": "any_fullscreen"}
            if "Game Capture" not in existing_sources:
                try:
                    client.create_input(scene_name, "Game Capture", "game_capture", gc_settings, True)
                except Exception as e:
                    print(f"Failed to create Game Capture input: {e}")
            else:
                try:
                    client.set_input_settings("Game Capture", gc_settings, True)
                except Exception as e:
                    print(f"Failed to update Game Capture input settings: {e}")

        # --------------------------------------------------------------
        # 1.5. PNGTuber Source (Overlay for games OR Main for Just Chatting)
        # --------------------------------------------------------------
        if pngtuber_cfg and pngtuber_cfg.get("enabled", True):
            png_window = pngtuber_cfg.get("window_title", "PNGTuber Plus")
            item_id = None
            
            if "PNGTuber" not in existing_sources:
                try:
                    resp = client.create_input(scene_name, "PNGTuber", "window_capture", {"window": png_window}, True)
                    item_id = getattr(resp, "sceneItemId", getattr(resp, "scene_item_id", None))
                except Exception as e:
                    print(f"Failed to create PNGTuber input: {e}")
            else:
                item_id = existing_sources["PNGTuber"]
                # Optionally update window target if it drifted
                try:
                    client.set_input_settings("PNGTuber", {"window": png_window}, True)
                except Exception:
                    pass
                
            # Apply layout transform
            if item_id is not None:
                try:
                    if is_chatting:
                        # Fullscreen / Centered version for Just Chatting
                        transform = {
                            "scaleX": 1.0,
                            "scaleY": 1.0,
                            "positionX": 100,  # rough center offset
                            "positionY": 100
                        }
                    else:
                        # Corner Overlay version for Games
                        pos = pngtuber_cfg.get("position", "bottom-left")
                        scale = pngtuber_cfg.get("scale", 0.3)
                        transform = {"scaleX": scale, "scaleY": scale}
                        
                        positions_map = pngtuber_cfg.get("positions", {})
                        if pos in positions_map:
                            transform["positionX"] = positions_map[pos]["x"]
                            transform["positionY"] = positions_map[pos]["y"]
                            
                    client.set_scene_item_transform(scene_name, item_id, transform)
                except Exception as e:
                    print(f"Failed to set PNGTuber transform: {e}")

        # --------------------------------------------------------------
        # 2. Desktop Audio
        # --------------------------------------------------------------
        if "Desktop Audio" not in existing_sources:
            try:
                client.create_input(scene_name, "Desktop Audio", "wasapi_output_capture", {}, True)
            except Exception as e:
                print(f"Failed to create Desktop Audio input: {e}")

        # --------------------------------------------------------------
        # 3. Mic
        # --------------------------------------------------------------
        if "Mic" not in existing_sources:
            try:
                client.create_input(scene_name, "Mic", "wasapi_input_capture", {}, True)
            except Exception as e:
                print(f"Failed to create Mic input: {e}")

        return {"success": True, "scene": scene_name, "configured": True}

    def set_pngtuber_position(self, pos_name: str, coords: dict, scale: float) -> dict:
        """Modify the position of the PNGTuber source in the current active scene."""
        client = self._connect()
        scene_resp = client.get_current_program_scene()
        scene_name = scene_resp.current_program_scene_name
        
        if "chatting" in scene_name.lower():
            return {"success": False, "error": "Cannot reposition PNGTuber in Just Chatting scene."}

        items_resp = client.get_scene_item_list(scene_name)
        item_id = None
        for s in getattr(items_resp, "scene_items", []):
            name = s.get("sourceName", s.get("source_name", "")) if isinstance(s, dict) else getattr(s, "sourceName", getattr(s, "source_name", ""))
            if name == "PNGTuber":
                item_id = s.get("sceneItemId", s.get("scene_item_id")) if isinstance(s, dict) else getattr(s, "sceneItemId", getattr(s, "scene_item_id", None))
                break
                
        if item_id is None:
            return {"success": False, "error": f"PNGTuber source not found in scene '{scene_name}'."}
            
        transform = {"positionX": coords["x"], "positionY": coords["y"], "scaleX": scale, "scaleY": scale}
        client.set_scene_item_transform(scene_name, item_id, transform)
        return {"success": True, "scene": scene_name, "position": pos_name}

    def set_pngtuber_enabled(self, enabled: bool) -> dict:
        """Show or hide the PNGTuber source in the current active scene."""
        client = self._connect()
        scene_resp = client.get_current_program_scene()
        scene_name = scene_resp.current_program_scene_name

        items_resp = client.get_scene_item_list(scene_name)
        item_id = None
        for s in getattr(items_resp, "scene_items", []):
            name = s.get("sourceName", s.get("source_name", "")) if isinstance(s, dict) else getattr(s, "sourceName", getattr(s, "source_name", ""))
            if name == "PNGTuber":
                item_id = s.get("sceneItemId", s.get("scene_item_id")) if isinstance(s, dict) else getattr(s, "sceneItemId", getattr(s, "scene_item_id", None))
                break
                
        if item_id is None:
            return {"success": False, "error": f"PNGTuber source not found in scene '{scene_name}'."}
            
        client.set_scene_item_enabled(scene_name, item_id, enabled)
        return {"success": True, "scene": scene_name, "enabled": enabled}

    # ------------------------------------------------------------------
    # Stream settings
    # ------------------------------------------------------------------
    def get_stream_service_settings(self):
        return self._connect().get_stream_service_settings()

    def set_stream_service_settings(self, stream_type: str, settings: dict):
        return self._connect().set_stream_service_settings(stream_type, settings)

    # ------------------------------------------------------------------
    # Stream control
    # ------------------------------------------------------------------

    def start_stream(self):
        try:
            client = self._connect()
            status = client.get_stream_status()
            print(f"Current stream status before start: {status.output_active}")
            if not status.output_active:
                client.start_stream()
                print("StartStream called successfully")
            else:
                print("Stream already active")
        except Exception as e:
            print(f"StartStream error: {e}")
            raise e

    def stop_stream(self) -> dict:
        """Stop the OBS stream. No-op (with a note) if not streaming."""
        client = self._connect()
        status = client.get_stream_status()

        if not status.output_active:
            return {"success": True, "was_streaming": False, "message": "Stream was not active."}

        client.stop_stream()
        return {"success": True, "was_streaming": True, "message": "Stream stopped."}

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------

    def get_status(self) -> dict:
        """
        Return a status dict containing:
          - connected (bool)
          - streaming (bool)
          - current_scene (str | None)
          - stream_timecode (str | None)
          - obs_version (str | None)
        """
        try:
            client = self._connect()

            stream_status = client.get_stream_status()
            scene_resp = client.get_current_program_scene()
            version_resp = client.get_version()

            return {
                "connected": True,
                "streaming": stream_status.output_active,
                "current_scene": scene_resp.current_program_scene_name,
                "stream_timecode": getattr(stream_status, "output_timecode", None),
                "obs_version": version_resp.obs_version,
            }
        except OBSSDKError as exc:
            self._client = None
            return {
                "connected": False,
                "streaming": False,
                "current_scene": None,
                "stream_timecode": None,
                "obs_version": None,
                "error": str(exc),
            }
        except Exception as exc:
            self._client = None
            return {
                "connected": False,
                "streaming": False,
                "current_scene": None,
                "stream_timecode": None,
                "obs_version": None,
                "error": f"Cannot reach OBS: {exc}",
            }
