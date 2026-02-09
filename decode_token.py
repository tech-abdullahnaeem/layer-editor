"""
Decode the real token from frontend to see its structure
"""
from jose import jwt

# Your real token from frontend
token = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VySWQiOiI1MWNkZTU3NS0xMjdhLTQxODktODhlMS04Y2E0MzM2Mzc4NzUiLCJvcmdJZCI6ImVmZDZiYjUxLTJiZDgtNGZjZi04MGU5LWRlMGJhZGUzZGFlNyIsImltcGVyc29uYXRlZCI6ZmFsc2UsInVzZXJFbWFpbCI6ImFmZWVmQGdtYWlsLmNvbSIsInVzZXJOYW1lIjoiQWZlZWYiLCJ1c2VyUm9sZSI6Im93bmVyIiwidXNlcklzQWN0aXZlIjp0cnVlLCJ1c2VyUGhvbmUiOiIxMjMxMzEyIiwidXNlckNvdW50cnkiOiJNaWRkbGUgRWFzdCIsInVzZXJFbmFibGVBdXRoIjpmYWxzZSwib3JnTmFtZSI6IkFmZWVmIiwib3JnVHlwZSI6IlN1cGVyT3JnIiwib3JnVHlwZU5hbWUiOiJTdXBlck9yZyIsIm9yZ093bmVyTmFtZSI6ImFmZWVmVXBkYXRlZCIsIm9yZ01heFBsYXllciI6NTAsIm9yZ1JlZ2lvbiI6Ik1pZGRsZSBFYXN0Iiwib3JnVGltZVpvbmUiOiJBRVNUIChVVEMrMTApIiwib3JnSW5kdXN0cnkiOiJHb3Zlcm5tZW50Iiwib3JnQ3VzdG9tUGxheWVyTG9nbyI6ZmFsc2UsInJpZ2h0RGF0YSI6WyJBbGxvdyB1c2VyIHRvIGFkZCBwbGF5ZXJzIiwiQWxsb3cgdXNlciB0byBjcmVhdGUgcGxheWVyIGdyb3VwcyIsIkFsbG93IHVzZXIgdG8gdmlldyB0aGUgZGFzaGJvYXJkIiwiQWxsb3cgdXNlciB0byB1cGxvYWQgZmlsZXMiLCJBbGxvdyB1c2VyIHRvIGNyZWF0ZSBjb21wb3NpdGlvbnMiLCJBbGxvdyB1c2VyIHRvIGNyZWF0ZSBhcHBzIiwiQWxsb3cgdXNlciB0byBjcmVhdGUgcGxheWxpc3RzIiwiQWxsb3cgdXNlciB0byBjcmVhdGUgYXVkaW8gcGxheWxpc3RzIiwiQWxsb3cgdXNlciB0byBjcmVhdGUgY2FtcGFpZ25zIiwiQWxsb3cgdXNlciB0byBwcmV2aWV3IGNhbXBhaWducyB0aGV5IGhhdmUgZWRpdCBhY2Nlc3MiLCJBbGxvdyB1c2VyIHRvIGNyZWF0ZSBjdXN0b20gbGF5b3V0cyIsIkFsbG93IHVzZXIgdG8gY3JlYXRlIGRhdGEgZmVlZHMiLCJBbGxvdyB1c2VyIHRvIHZpZXcgaGVhbHRoIGNoZWNrIiwiQWxsb3cgdXNlciB0byBjcmVhdGUgZ2VvZ3JhcGhpYyByZWdpb25zIiwiQWxsb3cgdXNlciB0byBjcmVhdGUgcmVwb3J0cyIsIkFsbG93IHVzZXIgdG8gY29ubmVjdCBpbnRlZ3JhdGlvbiBhY2NvdW50cyAoRmFjZWJvb2ssIFR3aXR0ZXIuLi4pIiwiQWxsb3cgYWRtaW5pc3RyYXRvciB0byBjcmVhdGUgYW5kIG1vZGlmeSByZXN0cmljdGVkIHVzZXIiXSwiaWF0IjoxNzY5MTc1MjQ5LCJleHAiOjE3NjkyNjE2NDl9.SOZexuRgwb4-o869iddAQiVFK9MOZGKTyCAhVDZP2YA"

# Decode without verification
decoded = jwt.decode(token, key="", options={"verify_signature": False})

print("=" * 60)
print("Token Structure from Your Frontend")
print("=" * 60)
print("\nDecoded Token:")
import json
print(json.dumps(decoded, indent=2))

print("\n" + "=" * 60)
print("Fields We Need:")
print("=" * 60)
print(f"Email: {decoded.get('userEmail')}")
print(f"Name: {decoded.get('userName')}")
print(f"User ID: {decoded.get('userId')}")

print("\n" + "=" * 60)
print("Backend Update Needed:")
print("=" * 60)
print("Your token uses 'userEmail' and 'userName' fields")
print("Need to update sync endpoint to check these fields!")
