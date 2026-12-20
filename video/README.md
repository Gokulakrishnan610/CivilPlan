# CivilPlan product video

A 1920×1080 product video made with [Remotion](https://www.remotion.dev), the same way as the Rova and Demo Studio videos.

| Video | Size | Length | Render |
|---|---|---|---|
| `CivilPlanVoice` | 1920×1080 | 3:37 | `npx remotion render CivilPlanVoice out/civilplan-product-video.mp4` |
| `CivilPlanMusic` | 1920×1080 | 2:31 | `npx remotion render CivilPlanMusic out/civilplan-product-video-music.mp4` |
| `CivilPlanLinkedIn` | 1080×1350 (4:5) | 1:00 | `npx remotion render CivilPlanLinkedIn out/civilplan-linkedin-60s.mp4` |
| `CivilPlanReel` | 1080×1920 (9:16) | 0:33 | `npx remotion render CivilPlanReel out/civilplan-instagram-reel.mp4` |

The LinkedIn cut shows each spoken line as a large caption above the scene, so it works with the sound off.

- **Look:** an architect's drawing set. Warm drafting paper, ink, a faint blueprint grid, terracotta for emphasis and sage for "passes". Every scene is a numbered sheet (A-000 to A-999) with a title block. The palette and fonts are in `src/ui.tsx` (`T`).
- **Scenes** are in `src/scenes.tsx`; their order and minimum lengths are in `src/Video.tsx`. With the voice-over, each scene stays on screen until its line has finished.
- **Footage:**
  - `public/shots/` holds 1920×1080 screenshots of the app, taken with Playwright from the dev build on a clean data folder (`.video-data`).
  - `public/renders/` holds Blender renders and the walkthrough recorded by the app.
  - `public/sheets/` holds the PDF drawing set.
  - `public/data/` holds the generated house (the opening plan draws itself from it) and its numbers.
- **Voice:** the lines are in `src/narration.json` (a full set and a shorter highlights set for the LinkedIn cut). `node scripts/make-voice.mjs` speaks them offline with Kokoro (the "Heart" voice, using the model Demo Studio already downloaded) and records each length in `src/voice-durations.json`.
- **Music:** `python3 scripts/make-music.py 240` writes an original lo-fi track (no samples, so no licence needed).
- `node_modules` is a link to `../../Rova-Video/node_modules` (the same versions). Run `npm install` here instead if that folder moves.

## Instagram reel (`src/Reel.tsx`)

- **Footage:** real only, no templates.
  - Screen recordings of the app in use (`public/rec/`: `brief.webm`, `model.webm`, `ai.webm`), recorded with Playwright at 1440×900 from the dev build on `.video-data`.
  - The Cycles renders, and the walkthrough the app recorded.
- **Cut:** on the beat of `public/music-reel.wav`, a 112 BPM version of the same generator (`python3 scripts/make-music-reel.py 36`).
- **Text:** short bold captions in the upper third, clear of Instagram's buttons. On screen recordings they sit on their own band above the footage. No voice-over, because reels mostly play muted.
- It is separate from the three videos above and changes none of them.
