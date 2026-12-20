# Shorts Autopilot

A zero-cost robot that runs a faceless YouTube Shorts + Instagram Reels channel.

Every day it:

1. **Researches trends** (Google Trends, Reddit, YouTube trending) and saves a report in `reports/`.
2. **Writes scripts** for the best ideas in your niche (Gemini free tier).
3. **Makes the videos**: neural voiceover (free Edge voices), NASA public-domain video and images first, then stock footage (Pexels/Pixabay),
   word-by-word animated captions, optional background music, 1080x1920.
4. **Asks you to approve** each video as a GitHub issue. Reply `/approve`, `/now`, `/reject` or `/title ...`.
5. **Posts twice a day** at the times in `.github/workflows/post.yml`.
6. **Drafts comment replies** every 6 hours as an issue. Reply `/approve all`, `/approve 1 3`, `/edit 2 ...` or `/skip`.

Everything runs on GitHub Actions (free for public repositories). Nothing is posted and no
reply is sent without your approval while `require_approval: true` in `config.yaml`.

Setup: follow **SETUP.md** once (about 60-90 minutes). Day to day: open the GitHub app,
look at the new issues, approve. About 10 minutes a day.

| File | What it does |
| --- | --- |
| `config.yaml` | Niche, voice, trend sources, posting options. Change and commit. |
| `autopilot/` | The code (trends, writer, tts, footage, video, youtube, instagram). |
| `.github/workflows/` | The schedules: make videos 03:00 UTC, post 14:30 and 23:30 UTC, comments every 6 h. |
| `assets/music/` | Drop royalty-free `.mp3` files here (YouTube Audio Library is free). |
| `state/state.json` | Topics already used and comments already seen. |
