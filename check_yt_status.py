import youtube_manager
import json
import os

def check_broadcasts():
    try:
        youtube = youtube_manager.get_authenticated_service()
    except Exception as e:
        print(f"Auth error: {e}")
        return
    
    print("--- Listing all your broadcasts ---")
    try:
        resp = youtube.liveBroadcasts().list(
            part="snippet,status,contentDetails",
            mine=True,
            broadcastType="all",
            maxResults=50
        ).execute()
        
        items = resp.get("items", [])
        if not items:
            print("No broadcasts found.")
        else:
            for item in items:
                snippet = item.get("snippet", {})
                status_info = item.get("status", {})
                print(f"ID: {item['id']}")
                print(f"  Title: {snippet.get('title')}")
                print(f"  LifeCycleStatus: {status_info.get('lifeCycleStatus')}")
                print(f"  Privacy: {status_info.get('privacyStatus')}")
                print(f"  Scheduled Start: {snippet.get('scheduledStartTime')}")
                print(f"  Studio URL: https://studio.youtube.com/video/{item['id']}/livestreaming")
                print("-" * 20)
                
    except Exception as e:
        print(f"Error listing broadcasts: {e}")

if __name__ == "__main__":
    check_broadcasts()
