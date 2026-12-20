#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: transcribe.sh INPUT_AUDIO [--output FILE] [--json]

Transcribe an audio file with the DeepSeek ASR API.
Requires: curl, ffmpeg, ffprobe, jq and env DEEPSEEK_API_KEY.
USAGE
}

INPUT=""
OUTPUT=""
JSON_MODE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    -o|--output)
      [[ $# -ge 2 ]] || { echo "Error: --output needs a path" >&2; exit 2; }
      OUTPUT="$2"; shift 2 ;;
    --json) JSON_MODE=1; shift ;;
    --api-key)
      echo "Error: pass the API key via DEEPSEEK_API_KEY environment variable" >&2; exit 2 ;;
    --*)
      echo "Error: unknown option: $1" >&2; usage >&2; exit 2 ;;
    *)
      if [[ -z "$INPUT" ]]; then INPUT="$1"; else echo "Error: unexpected argument: $1" >&2; exit 2; fi
      shift ;;
  esac
done

if [[ -z "$INPUT" ]]; then
  usage >&2
  exit 2
fi

if [[ ! -f "$INPUT" ]]; then
  echo "Error: input file not found: $INPUT" >&2
  exit 1
fi

for cmd in curl ffmpeg ffprobe; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Error: missing required command '$cmd'. Install with: apt-get update && apt-get install -y --no-install-recommends curl ffmpeg jq python3" >&2
    exit 127
  fi
done
if command -v jq >/dev/null 2>&1; then
  JSON_TOOL=jq
elif command -v python3 >/dev/null 2>&1; then
  JSON_TOOL=python3
else
  echo "Error: need jq or python3 to parse JSON. Install with: apt-get update && apt-get install -y --no-install-recommends curl ffmpeg jq" >&2
  exit 127
fi

json_has_text() {
  if [[ "$JSON_TOOL" == "jq" ]]; then
    jq -e 'has("text")' >/dev/null 2>&1
  else
    python3 -c 'import json,sys; d=json.load(sys.stdin); raise SystemExit(0 if isinstance(d,dict) and "text" in d else 1)'
  fi
}
json_text() {
  if [[ "$JSON_TOOL" == "jq" ]]; then
    jq -r '.text // ""'
  else
    python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("text") or "")'
  fi
}
json_duration_ms() {
  if [[ "$JSON_TOOL" == "jq" ]]; then
    jq -r '.duration_ms // 0'
  else
    python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("duration_ms") or 0)'
  fi
}

if [[ -z "${DEEPSEEK_API_KEY:-}" ]]; then
  echo "Error: DEEPSEEK_API_KEY is not set. Configure it in Settings -> Skill keys (or use a DeepSeek model API key)." >&2
  exit 2
fi

BASE="${DEEPSEEK_API_BASE:-https://api.deepseek.com}"
BASE="${BASE%/}"
if [[ -n "${DEEPSEEK_ASR_URL:-}" ]]; then
  URL="$DEEPSEEK_ASR_URL"
elif [[ "$BASE" == */v1 ]]; then
  URL="$BASE/tools/asr"
else
  URL="$BASE/v1/tools/asr"
fi

TMPDIR_WORK="$(mktemp -d "${TMPDIR:-/tmp}/deepseek-asr.XXXXXX")"
trap 'rm -rf "$TMPDIR_WORK"' EXIT

# Convert to 16 kHz mono 16-bit PCM WAV and split into <=110s segments.
ffmpeg -hide_banner -loglevel error -y -i "$INPUT" -vn -ac 1 -ar 16000 -c:a pcm_s16le \
  -f segment -segment_time 110 -reset_timestamps 1 "$TMPDIR_WORK/seg-%03d.wav"

shopt -s nullglob
SEGMENTS=("$TMPDIR_WORK"/seg-*.wav)
if [[ ${#SEGMENTS[@]} -eq 0 ]]; then
  echo "Error: ffmpeg produced no audio segments (unsupported or empty input?)" >&2
  exit 1
fi

DURATION_SEC="$(ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 "$INPUT" 2>/dev/null || echo 0)"
if ! [[ "$DURATION_SEC" =~ ^[0-9]+([.][0-9]+)?$ ]]; then DURATION_SEC=0; fi

: > "$TMPDIR_WORK/transcript.txt"
TOTAL_DURATION_MS=0
SEGMENT_COUNT=0

for seg in "${SEGMENTS[@]}"; do
  size=$(wc -c < "$seg" | tr -d ' ')
  if [[ "$size" -gt 8388608 ]]; then
    echo "Error: segment too large for DeepSeek ASR (>8MiB): $seg ($size bytes)" >&2
    exit 1
  fi

  HTTP_BODY_FILE="$TMPDIR_WORK/response.json"
  HTTP_CODE="$(curl -sS --max-time 700 -o "$HTTP_BODY_FILE" -w '%{http_code}' \
    -X POST "$URL" \
    -H "Authorization: Bearer $DEEPSEEK_API_KEY" \
    -F "file=@${seg};type=audio/wav")"
  RESPONSE="$(cat "$HTTP_BODY_FILE")"
  if [[ "$HTTP_CODE" != "200" ]]; then
    echo "Error: DeepSeek ASR HTTP $HTTP_CODE: $RESPONSE" >&2
    exit 1
  fi
  if ! printf '%s' "$RESPONSE" | json_has_text; then
    echo "Error: unexpected DeepSeek ASR response: $RESPONSE" >&2
    exit 1
  fi

  TEXT="$(printf '%s' "$RESPONSE" | json_text)"
  DUR_MS="$(printf '%s' "$RESPONSE" | json_duration_ms)"
  if ! [[ "$DUR_MS" =~ ^[0-9]+$ ]]; then DUR_MS=0; fi
  TOTAL_DURATION_MS=$((TOTAL_DURATION_MS + DUR_MS))
  SEGMENT_COUNT=$((SEGMENT_COUNT + 1))

  if [[ -n "$TEXT" ]]; then
    printf '%s\n' "$TEXT" >> "$TMPDIR_WORK/transcript.txt"
  fi
done

FULL_TEXT="$(cat "$TMPDIR_WORK/transcript.txt")"

if [[ -n "$OUTPUT" ]]; then
  mkdir -p "$(dirname "$OUTPUT")"
  printf '%s\n' "$FULL_TEXT" > "$OUTPUT"
fi

RATE="${DEEPSEEK_ASR_USD_PER_HOUR:-0.058}"
COST="$(awk -v d="${DURATION_SEC:-0}" -v r="$RATE" 'BEGIN { printf "%.8f", (d * r) / 3600.0 }')"

if [[ "$JSON_MODE" -eq 1 ]]; then
  if [[ "$JSON_TOOL" == "jq" ]]; then
    jq -n \
      --arg text "$FULL_TEXT" \
      --argjson duration_ms "$TOTAL_DURATION_MS" \
      --argjson segments "$SEGMENT_COUNT" \
      --argjson estimated_cost_usd "$COST" \
      --arg output "${OUTPUT:-}" \
      '{text: $text, duration_ms: $duration_ms, segments: $segments, estimated_cost_usd: $estimated_cost_usd, output: $output}'
  else
    python3 - "$FULL_TEXT" "$TOTAL_DURATION_MS" "$SEGMENT_COUNT" "$COST" "${OUTPUT:-}" <<'PY'
import json, sys
text, duration_ms, segments, cost, output = sys.argv[1:6]
print(json.dumps({
    "text": text,
    "duration_ms": int(duration_ms),
    "segments": int(segments),
    "estimated_cost_usd": float(cost),
    "output": output,
}, ensure_ascii=False))
PY
  fi
else
  printf '%s\n' "$FULL_TEXT"
fi
