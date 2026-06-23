# marker-pdf — Reference

Detailed flags, LLM-mode provider setup, and troubleshooting. The [SKILL.md](SKILL.md) covers the decision flow and common recipes; reach here when you need a specific flag or to wire up an LLM provider.

## Core flags (`marker_single` / `marker`)

| Flag | Purpose |
|---|---|
| `--output_dir PATH` | Where results go. Output is `<dir>/<name>/<name>.md`. |
| `--output_format` | `markdown` (default), `json`, `html`, `chunks`. |
| `--page_range` | **Zero-indexed.** Lists + ranges: `0,5-10,20`. |
| `--disable_ocr` | Skip OCR. Use for born-digital PDFs — big speedup. |
| `--disable_image_extraction` | Don't pull images out of the doc. |
| `--disable_multiprocessing` | Single-process; lower memory, slower. |
| `--config_json PATH` | Load any of these options from a JSON file instead of flags. |
| `--processors TEXT` | Comma-separated full module paths to override the processor list. |
| `--force_layout_block TEXT` | Treat every page as one block type (skips layout model). |
| `--lowres_image_dpi INT` | Page-image DPI for layout/line detection. Default 96. |
| `--highres_image_dpi INT` | Page-image DPI for OCR. Default 192. |
| `-d` / `--debug` | Debug mode — dumps intermediate images and data. |

### Output format guide

- **markdown** — notes, LLM input, human reading. The default and usually right.
- **json** — block tree with bounding boxes and types. For pipelines that need structure/positions.
- **chunks** — flat chunked blocks, convenient for RAG ingestion.
- **html** — web display.

## LLM mode (`--use_llm`)

`--use_llm` runs a second, model-assisted pass that improves merged-cell tables, equations, inline math, forms, and handwriting. It costs latency and (for hosted providers) API spend. Default provider is **Google Gemini**.

> **Always set `--gemini_model_name` — don't rely on the default.** marker's built-in default is `gemini-2.0-flash`, which Google has **retired**: a `--use_llm` run against it fails every LLM pass with `404 ... "This model models/gemini-2.0-flash is no longer available"`, marker logs `LLM did not return a valid response`, and you get a *non-LLM* result with no hard error (exit 0). Pass a current model, e.g. `--gemini_model_name gemini-2.5-flash`. List models your key can call with `curl "https://generativelanguage.googleapis.com/v1beta/models?key=$GEMINI_API_KEY"`.
>
> **Gemini needs paid-tier billing.** Some projects/regions report free-tier `limit: 0` and return `429 RESOURCE_EXHAUSTED` (`...free_tier_requests`). If you see `free_tier` in the error, the key's Google Cloud project has no usable quota — enable billing **on the same project the key belongs to** (an AI Studio key is bound to one project).

Pick a provider with `--llm_service <import path>` and pass its key:

| Provider | `--llm_service` | Key / config flags |
|---|---|---|
| Gemini (default) | `marker.services.gemini.GoogleGeminiService` | `--gemini_api_key`, `--gemini_model_name` |
| Claude | `marker.services.claude.ClaudeService` | `--claude_api_key`, `--claude_model_name` |
| OpenAI / compatible | `marker.services.openai.OpenAIService` | `--openai_api_key`, `--openai_base_url`, `--openai_model` |
| Ollama (local, free) | `marker.services.ollama.OllamaService` | `--ollama_base_url`, `--ollama_model` |
| Vertex AI | `marker.services.vertex.GoogleVertexService` | Vertex project config |
| Azure OpenAI | `marker.services.azure_openai.AzureOpenAIService` | Azure endpoint config |

```bash
# Gemini (default service) — set a CURRENT model; the built-in default is retired
marker_single doc.pdf --use_llm \
  --gemini_api_key "$GEMINI_API_KEY" \
  --gemini_model_name gemini-2.5-flash \
  --output_dir ./out

# Claude
marker_single doc.pdf --use_llm \
  --llm_service marker.services.claude.ClaudeService \
  --claude_api_key "$ANTHROPIC_API_KEY" --output_dir ./out

# Fully local via Ollama — no API spend
marker_single doc.pdf --use_llm \
  --llm_service marker.services.ollama.OllamaService \
  --ollama_base_url http://localhost:11434 --ollama_model llama3.2-vision \
  --output_dir ./out
```

Related LLM toggles: `--redo_inline_math` (re-process inline math blocks), and per-processor `--LLMTableProcessor_use_llm`, `--LLMEquationProcessor_use_llm`, etc., if you want to enable only specific LLM passes.

## OCR controls

OCR is on by default. Tuning flags (rarely needed): `--ocr_task_name` (surya OCR mode), `--ocr_space_threshold`, `--ocr_newline_threshold`, `--ocr_alphanum_threshold` adjust when a line is re-OCR'd. For clean digital PDFs, prefer `--disable_ocr` over tuning.

**Handwriting:** base OCR (surya) is trained mainly on *printed* text and transcribes handwriting poorly — expect dropped lines, wrong words, and misformatting (e.g. a note forced into a table). Always add `--use_llm --gemini_model_name gemini-2.5-flash` (or another vision provider) for handwritten scans; the LLM handwriting pass is a night-and-day improvement on real notes. Expect it to be slow: a single handwritten page can take ~8-10 min on Apple Silicon (MPS/CPU).

## Other commands

- **`marker_gui`** — launches a Streamlit web UI. Best entry point for non-CLI users: upload a file, pick options, click convert.
- **`marker_server`** — runs marker as a local HTTP API (FastAPI). Use to call marker from another app.
- **`marker_chunk_convert`** — distributes a large folder across multiple workers.
- **`marker_extract`** — LLM-driven structured extraction (pull specific fields out of documents).

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| First run hangs with no output | Downloading models (~3 GB), one-time. Caches to `~/Library/Caches/datalab` (macOS) / `~/.cache/datalab` (Linux); fast afterward. Wait, don't kill it. |
| Two runs both crawl | They share one GPU + the model download. Run sequentially. |
| `command not found: marker_single` | Not installed, or `~/.local/bin` not on PATH. Reinstall via `uv tool install --python 3.12 marker-pdf`. |
| `TypeError: unsupported operand type(s) for \|` on import | Running on Python ≤3.9. Marker needs 3.10+. `pip uninstall -y marker-pdf` then reinstall with the uv command above. |
| Garbled / empty text from a scan | Don't use `--disable_ocr`. Leave OCR on (default). For handwriting, also add `--use_llm` (see OCR controls). |
| Output ends in a runaway repeated phrase (`the state of the state of…`) | OCR repetition-hallucination on a blank/noisy region (common on scans with large empty areas). `--use_llm` does **not** strip it — it only fixes detected content blocks. Crop the scan to the content area before converting, or delete the junk block from the output. |
| Tables/equations mangled | Add `--use_llm` (see above). |
| `--use_llm` ran but output looks unchanged; log says `LLM did not return a valid response` | The LLM pass silently failed (exit stays 0). Check the log: `404 ...no longer available` → default Gemini model is retired, set `--gemini_model_name gemini-2.5-flash`. `429 ...free_tier` → enable paid billing on the key's project. |
| Out-of-memory on a huge PDF | Add `--disable_multiprocessing`, and/or convert in `--page_range` batches. |
| Verify before a long job | Always run `--page_range 0-1` first and inspect the output. |

## Install (canonical)

```bash
uv tool install --python 3.12 marker-pdf   # Python 3.10+ required
```

Installs six executables to `~/.local/bin`: `marker_single`, `marker`, `marker_gui`, `marker_server`, `marker_chunk_convert`, `marker_extract`.
