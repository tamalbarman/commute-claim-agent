# Google Auth A-to-Z Setup Guide (Gmail OAuth 2.0)

This guide explains how to create your own `credentials.json` in Google Cloud Console so the agent can read commute and broadband PDF receipts from your Gmail using **read-only OAuth 2.0** (`gmail.readonly`).

> **Note**: If you only plan to upload PDFs manually or drop them into `data/`, you do **not** need Google OAuth.

---

## Step 1: Create a Google Cloud Project

1. Go to the [Google Cloud Console](https://console.cloud.google.com/).
2. Click the project selector at the top and choose **New Project**.
3. Name it (e.g. `commute-claim-agent`) and click **Create**.

## Step 2: Enable the Gmail API

1. In the left sidebar, go to **APIs & Services → Library**.
2. Search for **Gmail API** and click **Enable**.

## Step 3: Configure the OAuth Consent Screen

1. Go to **APIs & Services → OAuth consent screen**.
2. Choose **External** (for personal `@gmail.com` accounts) and click **Create**.
3. Fill in the required fields (App name, User support email, Developer contact email) and click **Save and Continue**.
4. Under **Scopes**, click **Add or Remove Scopes**, add:
   - `https://www.googleapis.com/auth/gmail.readonly`
5. Under **Test users**, add your own Gmail address so you can sign in while the app is in Testing mode.

## Step 4: Create OAuth Client Credentials

1. Go to **APIs & Services → Credentials**.
2. Click **+ Create Credentials → OAuth client ID**.
3. Select **Desktop app** as the Application type and give it a name.
4. Click **Create**, then click **Download JSON**.
5. Rename the downloaded file to **`credentials.json`** and place it in the root of `commute-claim-agent/`.

> Alternatively, you can set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` as environment variables in `.env`.

## Step 5: Sign In

- Launch the app (`./run.sh` or `run.bat`) and sign in from the **Sync & Ingestion** tab, **or** run `./run.sh --cli` and select option **2**.
- The agent opens a local loopback listener (`http://localhost:8088`) with PKCE and `state` verification (with a manual code-paste fallback if needed).
- Once authorized, tokens are saved locally to `token.json` with `0600` owner-only permissions.

---

## Security Notes

- `credentials.json` and `token.json` are excluded by `.gitignore` and must **never** be committed to GitHub.
- The agent only requests `gmail.readonly` access and never sends, modifies, or deletes emails.
