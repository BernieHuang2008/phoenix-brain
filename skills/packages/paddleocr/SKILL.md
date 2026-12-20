---
name: paddleocr
description: Run PaddleOCR through its MCP server for OCR and document parsing (PaddleOCR-VL-1.8, PP-OCRv6, PP-StructureV3) and save text/Markdown/images.
when_to_use: Use when the user gives an image, scanned page, PDF, or screenshot and wants OCR text, structured Markdown, tables/layout parsing, or document-to-Markdown conversion.
---

# PaddleOCR (MCP)

This skill calls the `paddleocr-mcp` MCP server over stdio and returns text,
Markdown, or structured JSON. It automatically tries the three models in order:

1. `PaddleOCR-VL-1.8` (default) — document parsing to Markdown, best for PDFs,
   scanned documents, complex layouts and images.
2. `PP-OCRv6` — plain OCR text with confidence and line count.
3. `PP-StructureV3` — document structure parsing (layout, tables, Markdown).

## Automatic resilience (no agent action needed)

The script handles all transient and quota errors internally:
- If a model reaches its daily quota, the script remembers it for that day in
  `/cache/paddleocr/state.json` (Beijing date, UTC+8 by default; override with
  `PADDLEOCR_QUOTA_TZ_OFFSET_HOURS`) and automatically switches to the next model.
- If a model is unsupported by the installed `paddleocr-mcp` version, it is
  skipped and the next model is tried.
- Queue-full / busy / rate-limit (`429`, `503`, `timeout`, OCR queue full, etc.)
  errors are retried with exponential backoff (default 3 retries, controlled by
  `PADDLEOCR_MCP_MAX_RETRIES`, `PADDLEOCR_MCP_RETRY_BASE_SECONDS`), then the next
  model is tried.
- Auth/token errors stop immediately with a clear message; input errors (missing
  file, invalid PDF) stop immediately.
- Just call the script once and report the final result. Do not manually loop
  over models or retry errors yourself.

The default inference source is `aistudio` using an AI Studio access token.
The MCP server configuration mirrors:

```json
{
  "command": "uvx",
  "args": ["--from", "paddleocr-mcp", "paddleocr_mcp"],
  "env": {
    "PADDLEOCR_MCP_MODEL": "PaddleOCR-VL-1.8",
    "PADDLEOCR_MCP_PPOCR_SOURCE": "aistudio",
    "PADDLEOCR_MCP_AISTUDIO_ACCESS_TOKEN": "<access token>"
  }
}
```

## API key / token configuration

The server injects these from **Settings → Skill keys** into the container
environment:

- `PADDLEOCR_MCP_AISTUDIO_ACCESS_TOKEN` — AI Studio access token (required for
  `--source aistudio`).
- `PADDLEOCR_MCP_MODEL` — default model (defaults to `PaddleOCR-VL-1.8`).
- `PADDLEOCR_MCP_PPOCR_SOURCE` — default source (`aistudio`).

Never print the token or write it into workspace files. CLI flags `--model`
and `--source` override the defaults per call.

## Prerequisites (inside the agent container)

The script is Python 3 (stdlib only), but the MCP server itself is launched
with `uvx`:

```bash
apt-get update && apt-get install -y --no-install-recommends python3 curl ca-certificates
# If uvx is not already installed:
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
export UV_CACHE_DIR=/workspace/.uv-cache
export UV_PYTHON_INSTALL_DIR=/workspace/.uv-python
```

The first `uvx` run downloads `paddleocr-mcp` and its dependencies (can take a
while). Caching under `/workspace/.uv-cache` lets later agent runs reuse files.
If `uvx` is unavailable but `paddleocr_mcp` is importable by Python, the script
falls back to `python3 -m paddleocr_mcp`. You can override with
`PADDLEOCR_MCP_COMMAND` / `PADDLEOCR_MCP_ARGS`.

## Usage

Script path inside the container:
`/skills/paddleocr/scripts/paddleocr_mcp.py`

```bash
# Document / scanned PDF -> Markdown (default model PaddleOCR-VL-1.8)
/skills/paddleocr/scripts/paddleocr_mcp.py /workspace/doc.pdf --output /workspace/doc.md

# Plain OCR for an image
/skills/paddleocr/scripts/paddleocr_mcp.py /workspace/receipt.jpg --model PP-OCRv6 --output /workspace/receipt.txt

# Structure parsing (tables/layout), save extracted images too
/skills/paddleocr/scripts/paddleocr_mcp.py /workspace/report.pdf --model PP-StructureV3 \
  --output /workspace/report.md --images-dir /workspace/ocr-images

# Detailed JSON result
/skills/paddleocr/scripts/paddleocr_mcp.py /workspace/page.png --output-mode detailed
```

Options:
- `--model MODEL` default from `PADDLEOCR_MCP_MODEL` (`PaddleOCR-VL-1.8`);
  can be a comma-separated chain or `auto` for the default 3-model chain
- `--source SOURCE` default from `PADDLEOCR_MCP_PPOCR_SOURCE` (`aistudio`);
  other providers: `local`, `qianfan`, `self_hosted`
- `--output-mode simple|detailed`
- `--file-type image|pdf` (auto-detected from extension if omitted)
- `--runtime-params JSON` pipeline parameters passed to the model
- `--output FILE` save result text/Markdown to a file
- `--images-dir DIR` save images returned by document parsing
- `--timeout SECONDS` MCP request timeout (default 600)

The input file may be any absolute path accessible to the script (inside the
container use `/workspace/...`); relative paths are resolved against the
current directory.

## Notes

- For aistudio, the token is required; if missing, tell the user to configure
  **Settings → Skill keys → PaddleOCR AI Studio access token**.
- If the model name is rejected by the installed `paddleocr-mcp` version,
  report the supported model list from the error and try `PP-OCRv6` or
  `PP-StructureV3` (or the model version supported by the package).
- Save large results as Markdown/text under `/workspace` (or
  `/workspace/artifacts`) and reference the path in your final report.
