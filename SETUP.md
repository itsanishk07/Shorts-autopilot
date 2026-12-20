# Setup guide (one time, about 60-90 minutes, all free)

You never paste a password anywhere in this guide or in chat. Every key goes into
**GitHub secrets**, which are encrypted and only visible to the robot.

**Where secrets go:** your repo on GitHub > **Settings** > **Secrets and variables** >
**Actions** > **New repository secret**. Type the exact name shown in `CODE` font below,
paste the value, and click **Add secret**.

Do the steps in order. Tick them off as you go.

---

## Step 0. Accounts (15 min)

1. **Gmail**: create a new Google account just for the channel (use the channel name).
   Turn on 2-step verification.
2. **YouTube channel**: signed in with that Gmail, go to youtube.com > profile picture >
   **Create a channel**. Use the channel name and handle from the niche thread.
   Then open studio.youtube.com > **Settings** > **Channel** > **Feature eligibility** and verify
   your phone number (needed for custom thumbnails and longer uploads).
3. **Instagram**: create the account with the same name, then **Settings** > **Account type and tools** >
   **Switch to professional account** > **Creator** (or Business). No Facebook Page needed.
4. **GitHub repository**: on github.com, signed in as `itsanishk07`, click **+** > **New repository**.
   - Name: `shorts-autopilot`
   - Visibility: **Public** (Instagram must be able to download the video file, and public repos
     get unlimited free Actions minutes. Your keys stay private as secrets.)
   - Leave "Add a README" unticked. Click **Create repository**.
   - Then install the Claude GitHub App on it so Claude can push the code:
     https://github.com/apps/claude/installations/select_target

## Step 1. Gemini key: writes scripts and replies (3 min)

1. Go to https://aistudio.google.com/apikey and sign in with the channel Gmail.
2. Click **Create API key** (accept the terms, let it create a project).
3. Copy the key. Add secret **`GEMINI_API_KEY`**.

Free tier, no card needed. If Google renames the model, change `llm.model` in `config.yaml`.

## Step 2. Stock footage keys (5 min, backup to NASA footage which needs no key)

1. https://www.pexels.com/api/ > sign up > **Your API key** > copy. Secret **`PEXELS_API_KEY`**.
2. https://pixabay.com/api/docs/ > sign up > your key is shown in the "Parameters" section
   (after `key`). Secret **`PIXABAY_API_KEY`**. (Backup source, optional.)

## Step 3. YouTube API (20 min)

**3a. Google Cloud project**
1. Go to https://console.cloud.google.com, signed in with the channel Gmail.
   Accept the terms. No billing account is needed.
2. Top bar > project picker > **New project** > name `shorts-autopilot` > **Create**, then select it.
3. Menu > **APIs & Services** > **Library** > search **YouTube Data API v3** > **Enable**.

**3b. API key (for reading trending videos)**
1. **APIs & Services** > **Credentials** > **Create credentials** > **API key**. Copy it.
2. Click the key > **API restrictions** > **Restrict key** > tick **YouTube Data API v3** > **Save**.
3. Secret **`YOUTUBE_API_KEY`**.

**3c. OAuth consent screen**
1. **APIs & Services** > **OAuth consent screen** (may be called **Google Auth Platform**) > **Get started**.
2. App name `Shorts Autopilot`, support email = channel Gmail, Audience **External**, contact email, agree, **Create**.
3. **Audience** page > click **Publish app** > **Confirm**.
   This matters: in "Testing" mode Google expires the token every 7 days and posting would stop.
   You do not need Google verification for your own channel.

**3d. OAuth client**
1. **Credentials** (or **Clients**) > **Create credentials** > **OAuth client ID**.
2. Application type **Web application**, name `autopilot`.
3. Under **Authorized redirect URIs** click **Add URI** and paste exactly:
   `https://developers.google.com/oauthplayground`
4. **Create**. Copy the **Client ID** and **Client secret**.
   Secrets **`YOUTUBE_CLIENT_ID`** and **`YOUTUBE_CLIENT_SECRET`**.

**3e. Refresh token (lets the robot act for your channel)**
1. Open https://developers.google.com/oauthplayground
2. Click the gear icon (top right) > tick **Use your own OAuth credentials** > paste the Client ID
   and Client secret > close.
3. In the left box "Input your own scopes" paste this (one line) and click **Authorize APIs**:
   `https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.force-ssl`
4. Sign in with the **channel** Gmail, pick the **YouTube channel**, click **Advanced** >
   **Go to Shorts Autopilot (unsafe)** (it says this only because the app is yours and unreviewed) > **Continue**.
5. Back in the playground click **Exchange authorization code for tokens**.
6. Copy the **Refresh token**. Secret **`YOUTUBE_REFRESH_TOKEN`**.
7. Close the playground tab.

## Step 4. YouTube API audit (10 min to send, then wait)

YouTube locks every video uploaded by a new API project as **private** until the project passes a
free compliance audit. Until then the robot runs in `youtube: "manual"` mode: when a video is
approved it posts a ready-made "upload kit" (video link, title, description) on the issue and you
upload it in the YouTube app in about a minute. Comment replies on YouTube work right away.

1. Open https://support.google.com/youtube/contact/yt_api_form
2. Choose the audit / quota extension option and fill it in honestly, for example:
   - What it does: "A private tool that uploads short videos I create to my own channel
     (channel URL) and posts replies I approve to comments on my own videos."
   - Users: "Only me, the channel owner."
   - Project number: Google Cloud console > project dashboard > **Project number**.
3. When Google approves, edit `config.yaml`: `youtube: "api"`. Posting is then fully automatic.

## Step 5. Instagram API (15 min)

1. Go to https://developers.facebook.com and log in (a Facebook account is needed to be a Meta
   developer; your personal one is fine, it is not shown on the Instagram account).
   Click **Get started** / **Register** if asked.
2. **My Apps** > **Create app** > name `shorts-autopilot` > use case **Manage messaging & content
   on Instagram** > no business portfolio > **Create app**.
3. In the app: **Instagram** > **API setup with Instagram login**.
4. Section **Generate access tokens** > **Add account** > log in with the **channel's Instagram**
   account > allow everything it asks.
   If asked to add a tester first: **App roles** > **Roles** > **Add people** > **Instagram Tester** >
   enter the Instagram username, then accept the invite in Instagram:
   **Settings** > **Website permissions** > **Apps and websites** > **Tester invites**.
5. Click **Generate token** next to the account and copy it (starts with `IG`).
   Secret **`INSTAGRAM_ACCESS_TOKEN`**.
6. Make sure the permissions include `instagram_business_basic`,
   `instagram_business_content_publish` and `instagram_business_manage_comments`.
   The app can stay in Development mode because it only posts to your own account.

## Step 6. Turn on the robot

1. Once Claude has pushed the code: repo > **Actions** tab > if asked, click
   **I understand my workflows, go ahead and enable them**.
2. `config.yaml` is already set for the space niche ("Cosmic Pocket"). If you pick a different
   name later, edit `channel.name` in GitHub (pencil icon) and **Commit changes**.
3. **Actions** > **1. Daily trends + make videos** > **Run workflow**. About 10 minutes later
   you'll have 3 new issues to review.
4. Install the **GitHub** mobile app and turn on notifications for this repo
   (**Watch** > **All activity**) so new videos and comment drafts reach your phone.

## Step 7. Keep Instagram connected (5 min, optional but recommended)

Instagram tokens expire after 60 days. A workflow renews it twice a month; to let it save the new
token it needs a GitHub token:

1. github.com > profile picture > **Settings** > **Developer settings** > **Personal access tokens** >
   **Fine-grained tokens** > **Generate new token**.
2. Name `autopilot-secrets`, expiration up to 1 year, **Only select repositories** > `shorts-autopilot`.
3. **Repository permissions** > **Secrets** > **Read and write**. Generate, copy.
4. Secret **`GH_PAT`**. Set a reminder to renew it before it expires.

Without it, regenerate the Instagram token by hand (step 5.5) every ~55 days.

---

## Secret checklist

| Secret | From step | Needed for |
| --- | --- | --- |
| `GEMINI_API_KEY` | 1 | scripts, reply drafts (required) |
| `PEXELS_API_KEY` | 2 | footage (optional; Pexels paused new keys in Dec 2026) |
| `PIXABAY_API_KEY` | 2 | stock footage (required) |
| `YOUTUBE_API_KEY` | 3b | YouTube trending research (recommended) |
| `YOUTUBE_CLIENT_ID` | 3d | YouTube comments, later uploads |
| `YOUTUBE_CLIENT_SECRET` | 3d | same |
| `YOUTUBE_REFRESH_TOKEN` | 3e | same |
| `INSTAGRAM_ACCESS_TOKEN` | 5 | Reels posting and comments |
| `GH_PAT` | 7 | auto-renewing the Instagram token |

## Daily routine (optional, about 10 minutes)

- Videos post themselves. Each morning 3 "Review: ..." issues appear. If you do nothing, the
  oldest one goes out at each posting slot once it is 6 hours old. You can still `/reject`
  a bad one, `/approve` a favourite to put it first, or `/now` to post at once.
  Set `auto_post_after_hours: 0` in `config.yaml` if you want to approve every video.
- Comment replies always wait for you: open "Comment replies to approve" and comment `/approve all`.
- In manual YouTube mode (until the audit passes): copy the upload kit into the YouTube app.

## Rules the robot follows (and you should too)

- Facts must be true. Spot-check the sources listed on each issue.
- NASA media is public domain, but never use the NASA logo or imply NASA endorses the channel.
- Stock footage from Pexels/Pixabay is free for commercial use; credits go in the description.
- Use only music you have rights to (YouTube Audio Library tracks are safe on YouTube; on
  Instagram prefer silence or add trending audio by hand).
- If a video ever shows realistic AI-made people or events, set `mark_as_ai_altered: true`.
- YouTube's Partner Program rejects mass-produced repetitive content. Keep scripts varied and
  genuinely useful, and reject weak drafts.
