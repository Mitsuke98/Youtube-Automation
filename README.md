# YouTube Automation & OBS Controller

A powerful Python-based automation system for streamers. This project provides a Flask-based REST API to control OBS Studio, launch games (Steam and custom), manage PNGTuber overlays, and automate YouTube Live broadcasts.

## 🚀 Features

- **One-Click Stream Start**: Automatically launches your game, waits for the window, switches to the correct OBS scene, and starts both the OBS stream and YouTube broadcast.
- **YouTube API Integration**: Dynamically creates or reuses YouTube broadcasts, injects stream keys into OBS, and transitions the broadcast to 'live' status.
- **OBS WebSocket Control**: Seamlessly switches scenes and manages sources (Game Capture, Desktop Audio, Mic, etc.).
- **PNGTuber Support**: Integrated support for PNGTuber Plus, including automatic launching and scene positioning (bottom-left, bottom-right, etc.).
- **Game Detection**: Auto-detects installed Steam games and supports custom game paths.
- **Test Dashboard**: Includes a built-in web interface at `http://localhost:5000/` to test all controls.

## 🛠️ Prerequisites

1. **Python 3.10+**
2. **OBS Studio**: With the [WebSocket plugin](https://obsproject.com/forum/resources/obs-websocket-remote-control-obs-studio-from-websockets.466/) enabled (standard in OBS 28+).
3. **Google Cloud Project**: A project with the YouTube Data API v3 enabled and an OAuth 2.0 Client ID (JSON file).
4. **PNGTuber Plus** (Optional): If you use a PNGTuber avatar.

## 📦 Installation

1. **Clone the repository**:
   ```bash
   git clone https://github.com/yourusername/YoutubeAutomation.git
   cd YoutubeAutomation
   ```

2. **Create a virtual environment**:
   ```bash
   python -m venv venv
   .\venv\Scripts\activate  # On Windows
   source venv/bin/activate  # On Linux/macOS
   ```

3. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

## ⚙️ Configuration

### 1. YouTube API Setup
- Place your OAuth 2.0 Client Secret JSON file in the root directory and rename it to `client_secret.json`.
- On the first run, the script will open a browser window for you to log in and authorize the app.

### 2. Environment Variables
Create a `.env` file in the root directory (this is ignored by Git):
```env
# OBS Settings
OBS_PASSWORD=your_obs_websocket_password

# YouTube Settings (Optional fallback)
YOUTUBE_STREAM_KEY=your_stream_key
```

### 3. Config.json
Edit `config.json` to map your games to OBS scenes:
```json
{
  "obs": {
    "host": "127.0.0.1",
    "port": 4455,
    "password": "YOUR_OBS_PASSWORD",
    "exe_path": "C:/Program Files/obs-studio/bin/64bit/obs64.exe"
  },
  "scenes": {
    "minecraft": "Minecraft Scene",
    "fortnite": "Fortnite Scene"
  },
  "games": {
    "minecraft": {
      "type": "steam",
      "appid": "1672970",
      "process_name": "Minecraft.exe",
      "window_title": "Minecraft"
    }
  }
}
```

## 🎮 Usage

1. **Start the server**:
   ```bash
   python server.py
   ```
2. **Open the Dashboard**: Navigate to `http://localhost:5000` in your browser.
3. **Start Streaming**: Select a game from the list and click **Start Stream**.

## 📂 Project Structure

- `server.py`: The Flask backend and API endpoints.
- `youtube_manager.py`: Logic for YouTube API interactions.
- `obs_controller.py`: OBS WebSocket integration.
- `game_launcher.py`: Logic for starting and detecting games.
- `check_yt_status.py`: A utility script to verify your current YouTube broadcasts.

## 🛡️ License

This project is licensed under the MIT License - see the LICENSE file for details.

---
*Note: This project is for educational and personal use. Ensure you comply with YouTube's Terms of Service when using automated tools.*
