# Project: rec — Recording-to-Obsidian Pipeline

## Stack

- Python 3.12, uv
- Click 8.x (CLI), Rich (terminal output), Jinja2 (templates)
- ffmpeg (recording), parec (silence detection)
- mistralai SDK (Voxtral transcription)
- claude CLI via subprocess (classification + synthesis) — NOT the Anthropic SDK
- google-api-python-client (Drive sync)
- Linux, X11, PipeWire+PulseAudio, i3 WM

## Commands

```bash
build:   uv pip install -e .
run:     .venv/bin/rec --help
test:    .venv/bin/rec status  # quick smoke test (no recording needed)
```

## Architecture

### Data Flow

```
inbox/ (temp) → recordings/{project}/{date - name}/ (permanent)
                                 ↓
                    Obsidian vault (synthesis copy)
                    Google Drive (full folder upload)
```

### Key Design Decisions

- **Claude CLI (`claude -p`), not Anthropic SDK**: All AI calls go through subprocess to the `claude` CLI with `--output-format json --json-schema`. The CLI returns `{"result": "<json-string>"}` — double parse required.
- **ffmpeg SIGINT, not SIGTERM**: ffmpeg needs SIGINT to finalize file headers properly.
- **Silence monitor as separate process**: `parec` streams raw PCM, computes RMS dB per second, runs alongside ffmpeg.
- **Project metadata vs recording data**: `{project}/glossary.md` and `scoring.md` are committed (tracked knowledge). `recordings/` and `inbox/` are gitignored (large media).
- **Runtime state**: PID file + state.json in `$XDG_RUNTIME_DIR/rec/`.

### Module Responsibilities

| Module | Role |
|--------|------|
| `config.py` | TOML loader, `PROJECT_ROOT`, all path resolution |
| `recorder.py` | ffmpeg process lifecycle, xrandr parsing, pactl source detection |
| `cli.py` | Click commands, desktop notifications, background process spawning |
| `silence.py` | Standalone process: parec → RMS dB → warn/auto-stop |
| `transcriber.py` | Mistral API wrapper, glossary term loading |
| `agents.py` | Claude CLI subprocess: classify + synthesize with JSON schemas |
| `processor.py` | 10-step pipeline orchestrator, Jinja2 rendering |
| `gdrive.py` | OAuth2 flow, incremental folder sync with mtime tracking |

## File Layout

```
config.toml              # settings
projects.md              # project descriptions for AI classification
templates/*.j2           # output templates
{project}/glossary.md    # domain terms (transcription context bias)
{project}/scoring.md     # scoring rubric (synthesis quality)
recordings/{project}/    # output folders (gitignored)
inbox/                   # temp recordings (gitignored)
rec/                     # Python package
```

## Gotchas

- `timestamp_granularities` param is incompatible with `language` param in Mistral API — always use auto-detection
- Claude CLI `--json-schema` output needs double JSON parse: `json.loads(stdout)["result"]` → `json.loads(result)`
- ffmpeg video input ordering matters: x11grab must come before pulse inputs
- `start_new_session=True` on all subprocesses — they must survive terminal close
- Silence monitor watches mic only (not system audio — would give false positives from playback)

## TODO

- [ ] Fill `projects.md` with real project descriptions
- [ ] Add domain terms to `{project}/glossary.md` files
- [ ] Define scoring criteria in `{project}/scoring.md` files
- [ ] Set up Google Cloud credentials and `rec auth`
- [ ] Fill `gdrive_folder_id` per project in `config.toml`
- [ ] End-to-end test with a real recording
