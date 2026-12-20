---
name: deepseek-asr
description: Transcribe audio files to text with the DeepSeek Speech-to-Text API (multilingual, auto language detection, USD cost estimate).
when_to_use: Use when the user provides an audio file (wav/mp3/m4a/ogg/flac/etc.) and wants a transcript, subtitles, meeting notes, or wants to analyze spoken content.
---

# DeepSeek ASR (Speech to Text)

Use the DeepSeek `/v1/tools/asr` API to transcribe an audio file. This skill
handles format conversion, splitting long audio into <=120s segments, calling
the API, merging transcripts, and estimating the audio billing cost.

## Prerequisites (inside the agent container)

Install the command-line tools once before running the script:

```bash
apt-get update && apt-get install -y --no-install-recommends curl ffmpeg jq
# If jq is unavailable, python3 is used as a JSON parser fallback (apt-get install -y python3)
```

## API key

The script reads `DEEPSEEK_API_KEY` from the environment. It is injected from
the server's Skill settings (Settings → Skill keys), or falls back to the
DeepSeek model API key configured in Settings → Models. You can also pass a
separate key by setting `DEEPSEEK_API_KEY` in the container environment if the
leader spawned you with it. Never print or write the key into the workspace.

## Usage

The script is mounted read-only at `/skills/deepseek-asr/scripts/transcribe.sh`.

```bash
/skills/deepseek-asr/scripts/transcribe.sh /workspace/audio.mp3
/skills/deepseek-asr/scripts/transcribe.sh /workspace/audio.m4a --output /workspace/transcript.txt
/skills/deepseek-asr/scripts/transcribe.sh /workspace/audio.wav --json
```

Options:
- `--output FILE` / `-o FILE`: also write the transcript text to FILE.
- `--json`: print a JSON summary (`text`, `duration_ms`, `segments`, `estimated_cost_usd`).
- `--api-key KEY` is intentionally NOT provided; use the environment variable.

Environment overrides:
- `DEEPSEEK_API_KEY` (required)
- `DEEPSEEK_API_BASE` default `https://api.deepseek.com`
- `DEEPSEEK_ASR_URL` override the full endpoint URL
- `DEEPSEEK_ASR_USD_PER_HOUR` default `0.058` (limited-time 50% off list price; list price is `0.116`)

## API limits (handled by the script)

- Request format: `file` field in `multipart/form-data`.
- Audio format accepted by DeepSeek: 16-bit PCM WAV or Ogg Opus. The script
  always converts input to 16 kHz mono 16-bit PCM WAV.
- Max duration per request: 120 seconds. The script splits audio into 110s
  segments and concatenates the texts in order.
- Max file size: 8 MiB per request (110s 16k mono PCM is ~3.5 MB).
- No language parameter; the language is auto-detected (zh, yue, en, ja, ko,
  de, fr, es, pt, it, ru, ar, hi, id, vi, th, tr, ms, fil, pl, hu).
- Billing is per audio second (fractions of a second count as 1 second).

## Notes

- If the script reports missing tools, run the apt-get install command above.
- If the API returns an error, include the status/body in your report and check
  the key configuration; do not retry in a tight loop.
- Save long transcripts to `/workspace/transcript.txt` and mention the path in
  your final report. If you also produce a summary, you can use the transcript
  as a normal text file.
