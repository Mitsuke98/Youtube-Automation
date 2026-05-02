import os
import json
from datetime import datetime, timezone, timedelta
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/youtube"]
CLIENT_SECRETS_FILE = "client_secret.json"
TOKEN_FILE = "token.json"

CURRENT_BROADCAST_FILE = "current_broadcast.json"

def get_authenticated_service():
    creds = None
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
    
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(CLIENT_SECRETS_FILE):
                raise FileNotFoundError(
                    f"OAuth 2.0 Secret file '{CLIENT_SECRETS_FILE}' not found! "
                    "Please download it from Google Cloud Console and place it in the project root."
                )
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRETS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)
        
        with open(TOKEN_FILE, "w") as token:
            token.write(creds.to_json())
            
    return build("youtube", "v3", credentials=creds)

def get_existing_broadcast(youtube) -> dict | None:
    """Check JSON then YouTube for an active or ready broadcast to reuse."""
    if os.path.exists(CURRENT_BROADCAST_FILE):
        try:
            with open(CURRENT_BROADCAST_FILE, "r") as f:
                data = json.load(f)
            b_id = data.get("broadcast_id")
            if b_id:
                resp = youtube.liveBroadcasts().list(part="status", id=b_id).execute()
                items = resp.get("items", [])
                if items:
                    status = items[0]["status"]["lifeCycleStatus"]
                    if status in ("ready", "active"):
                        return data
        except Exception:
            pass

    try:
        # Fetch all broadcasts and filter manually to avoid parameter compatibility issues
        resp = youtube.liveBroadcasts().list(
            part="snippet,status,contentDetails",
            mine=True,
            broadcastType="all",
            maxResults=50
        ).execute()
        
        for item in resp.get("items", []):
            status = item["status"]["lifeCycleStatus"]
            if status in ("ready", "active"):
                b_id = item["id"]
                bound_stream_id = item.get("contentDetails", {}).get("boundStreamId")
                
                stream_key = ""
                if bound_stream_id:
                    s_resp = youtube.liveStreams().list(
                        part="cdn",
                        id=bound_stream_id
                    ).execute()
                    s_items = s_resp.get("items", [])
                    if s_items:
                        stream_key = s_items[0]["cdn"]["ingestionInfo"]["streamName"]
                
                if not stream_key:
                    continue
                    
                data = {
                    "success": True,
                    "broadcast_id": b_id,
                    "stream_id": bound_stream_id,
                    "stream_key": stream_key,
                    "reused": True
                }
                with open(CURRENT_BROADCAST_FILE, "w") as f:
                    json.dump(data, f, indent=4)
                return data
    except Exception as e:
        print(f"Error searching for existing broadcasts: {e}")
            
    return None

def create_broadcast(title: str, description: str, privacy_status: str) -> dict:
    """
    Creates a YouTube broadcast and stream if one is not ready, bypassing duplicate spam, 
    binds them, and returns broadcast details including stream key.
    """
    youtube = get_authenticated_service()
    
    existing = get_existing_broadcast(youtube)
    if existing:
        print(f"Reusing existing YouTube broadcast: {existing['broadcast_id']}")
        return existing
    
    print("No active broadcast found. Creating a new one...")
    now = datetime.now(timezone.utc)
    # Give a 30 second buffer for scheduled start time
    start_time = (now + timedelta(seconds=30)).isoformat().replace("+00:00", "Z")
    
    broadcast_body = {
        "snippet": {
            "title": title,
            "description": description,
            "scheduledStartTime": start_time
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False
        }
    }
    
    broadcast_resp = youtube.liveBroadcasts().insert(
        part="snippet,status",
        body=broadcast_body
    ).execute()
    
    broadcast_id = broadcast_resp["id"]
    
    stream_body = {
        "snippet": {
            "title": f"Stream for {title}"
        },
        "cdn": {
            "frameRate": "variable",
            "ingestionType": "rtmp",
            "resolution": "variable"
        }
    }
    
    stream_resp = youtube.liveStreams().insert(
        part="snippet,cdn",
        body=stream_body
    ).execute()
    
    stream_id = stream_resp["id"]
    stream_key = stream_resp["cdn"]["ingestionInfo"]["streamName"]
    
    youtube.liveBroadcasts().bind(
        part="id,contentDetails",
        id=broadcast_id,
        streamId=stream_id
    ).execute()
    
    print(f"YouTube Studio URL: https://studio.youtube.com/video/{broadcast_id}/livestreaming")
    
    data = {
        "success": True,
        "broadcast_id": broadcast_id,
        "stream_id": stream_id,
        "stream_key": stream_key,
        "reused": False
    }
    with open(CURRENT_BROADCAST_FILE, "w") as f:
        json.dump(data, f, indent=4)
        
    return data

def start_broadcast(broadcast_id: str) -> dict:
    """Transition a broadcast to 'live' status so YouTube starts receiving data."""
    youtube = get_authenticated_service()
    import time
    
    # Wait up to 60 seconds for stream to be active
    last_err = None
    for _ in range(20):
        time.sleep(3.0)
        try:
            resp = youtube.liveBroadcasts().transition(
                broadcastStatus="live",
                id=broadcast_id,
                part="id,status"
            ).execute()
            return {"success": True, "status": resp["status"]["lifeCycleStatus"]}
        except Exception as e:
            if "transitionNotAllowed" in str(e) or "invalidTransition" in str(e):
                pass
            last_err = e
            
    # Check if it actually went live before returning error
    try:
        b_resp = youtube.liveBroadcasts().list(part="status", id=broadcast_id).execute()
        if b_resp["items"][0]["status"]["lifeCycleStatus"] == "live":
            return {"success": True, "status": "live"}
    except Exception:
        pass
        
    return {"success": False, "error": str(last_err)}
