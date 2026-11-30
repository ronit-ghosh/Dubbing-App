# Video Dubber

Upload a video, pick languages, and get dubbed versions with AI voices and matching subtitles. Everything runs on free services or local models, on an ordinary laptop.

```mermaid
flowchart LR
  U[Upload] --> A[Extract audio<br/>FFmpeg]
  A --> T[Transcribe<br/>local Whisper]
  T --> TR[Translate<br/>MyMemory / offline Argos]
  TR --> V[Voice each line<br/>edge-tts]
  V --> F[Fit timing<br/>speed up ≤1.15–1.3×]
  F --> M[Mix + subtitles<br/>MP4, audio, SRT/VTT]
```

## Run it

Requirements: Python 3.11+, Node 20+, FFmpeg on `PATH`.

```powershell
# backend (terminal 1)
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\uvicorn app.main:app --port 8000

# frontend (terminal 2)
cd frontend
npm install
npm run dev        # http://localhost:3000
```

To get a 35-second test clip: `backend\.venv\Scripts\python scripts\make_sample.py` creates `samples/allhands_sample.mp4`.

## What you get

- **Upload** an MP4 or MOV (up to 2 GB), choose the spoken language and one or more target languages.
- **Live progress** for each language: Listening → Translating → Voicing → Mixing.
- **Compare** the original and any dub side by side. One play button drives both videos in sync; you choose which audio to hear, and subtitles can be toggled on the dub.
- **Download** the dubbed MP4, the audio track (M4A) and subtitles (SRT) for each language.
- **Add more languages later.** The transcript is reused, so only translation and voicing run again.

## Free stack

| Step | Default (free) | Optional paid upgrade |
|---|---|---|
| Transcription | faster-whisper `base`, int8 on CPU (model downloaded once) | `OPENAI_API_KEY` |
| Translation | Offline first: Argos models (~100 MB per language) where they exist, NLLB-200 for the rest, e.g. Tamil (one 605 MB model). MyMemory online (no key, ~5k chars/day) only if neither is installed | `ANTHROPIC_API_KEY`: Claude, which can also shorten lines to fit timing |
| Voices | edge-tts (free Microsoft neural voices; needs internet) | `ELEVENLABS_API_KEY` or `AZURE_SPEECH_KEY` |
| Speaker labels | one voice per video | `HF_TOKEN` + `requirements-gpu.txt` (pyannote) |
| Background music kept | off | `requirements-gpu.txt` (Demucs) |

**Low resource use:**
- Whisper runs on CPU with greedy decoding.
- At most 2 languages run at a time, with 4 parallel voice calls.
- At most 2 translation models are loaded in RAM.
- Audio is mixed in 30-second windows.

Measured on the sample, the API process peaked at about 330 MB while dubbing 5 languages, and mixing a 1-hour soundtrack used under 200 MB. All settings are in `.env.example`.

**Timing:** a dubbed line that runs longer than the original is sped up (up to 1.15×, or 1.3× if it would otherwise talk over the next line). Free machine translation can't shorten sentences, so some languages run a little long. Claude translation (`ANTHROPIC_API_KEY`) rewords long lines first.

### Offline NLLB model (Tamil and other languages without an Argos model)

Run `scripts\setup_nllb.ps1` once. It converts Meta's official `facebook/nllb-200-distilled-600M` weights to an int8 model in `backend/data/nllb` (605 MB). It needs about 4 GB of free disk temporarily and deletes the temporary files afterwards. **The NLLB licence is CC-BY-NC-4.0: non-commercial use only.** It uses about 600 MB of RAM, and only while dubbing a language that needs it.

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/videos` | create a video, returns an upload URL |
| PUT | `/uploads/{key}` | upload the file (signed URL) |
| POST | `/videos/{id}/jobs` | dub into a list of languages |
| GET | `/videos`, `/videos/{id}` | list videos; status, progress and download links |
| POST | `/jobs/{id}/retry` | retry a failed dub |
| DELETE | `/jobs/{id}`, `/videos/{id}` | remove a dub or a whole video |

Interactive docs: http://localhost:8000/docs

## Layout

```
backend/app/
  main.py              REST API
  models.py            videos, speakers, jobs, segments, translations
  pipeline/run.py      extract → transcribe → translate → voice → fit → mix
  pipeline/            segmenter, media (FFmpeg), subtitles
  providers/           transcribe, translate + free_mt, tts, diarize, separate
  tasks.py             in-process thread queue (or Celery)
frontend/app/          Next.js + Tailwind: home (upload + library), video page (compare + downloads)
.claude/skills/ui-ux-pro-max   design skill used for the UI
```

## Tests

```powershell
cd backend
.venv\Scripts\python -m pytest -q     # needs samples/allhands_sample.mp4
```

## Docker

`docker compose up --build` runs the API, a Celery worker, the web app, Postgres, Redis and MinIO. This path is written but hasn't been tested here.
