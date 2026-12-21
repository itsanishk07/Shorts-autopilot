# Shorts Autopilot

A zero-cost robot that runs a faceless YouTube Shorts + Instagram Reels channel.

It is run by an AI team. You talk only to the **Chief of Staff**, on the GitHub issue
"Talk to the Chief of Staff" (write there in plain words; it replies within minutes).

| Agent | Job | Model (config `llm.roles`) |
| --- | --- | --- |
| Chief of Staff | Runs the team daily, follows your guidance, posts the "Daily plan", answers you | Claude if `ANTHROPIC_API_KEY` is set, else Gemini |
| Trend scout | Google Trends, Google News, YouTube, Wikipedia most-read, Steam, Reddit: ranks today's best angles with evidence | Gemini (free) |
| Writer | Story-driven scripts in beats: hook, open question, payoff, loop ending; an editor pass | Claude / Gemini |
| Music scout | Apple Music chart + niche Shorts: sets the original score's mood and tempo, suggests an optional Instagram sound | Gemini (free) |
| Critic | Scores hook, trend fit, story, tone, accuracy, visuals; weak scripts get one rewrite or are dropped | Claude / Gemini |
| Producer | Voice (free Edge neural), NASA / Wikimedia Commons / optional AI stills, beat-timed cuts, captions, original score | code, no AI cost |
| **You** | `/approve`, `/now`, `/reject`, `/title ...` on each video's review issue. Nothing posts without it. | |

Comment replies are drafted every 6 hours as an issue: `/approve all`, `/approve 1 3`, `/edit 2 ...` or `/skip`.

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
