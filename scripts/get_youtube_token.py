"""Optional alternative to the OAuth Playground (SETUP.md step 3).

Run on your own computer:  pip install google-auth-oauthlib && python scripts/get_youtube_token.py client_secret.json
A browser opens, you sign in with the channel's Google account, and the refresh token is printed.
Save it as the YOUTUBE_REFRESH_TOKEN secret. Never commit client_secret.json.
"""
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.force-ssl"]

flow = InstalledAppFlow.from_client_secrets_file(sys.argv[1] if len(sys.argv) > 1 else "client_secret.json", SCOPES)
creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
print("\nYOUTUBE_REFRESH_TOKEN =", creds.refresh_token)
