# rec — Recording-to-Obsidian Pipeline

Lightweight CLI tool that replaces OBS for capturing audio/video recordings, then automatically transcribes, classifies, synthesizes, and archives them into an Obsidian vault and Google Drive.

## How It Works

```
Hotkey (i3) → rec CLI → ffmpeg → inbox/
                                    ↓ (on stop)
                     Post-processing pipeline (background)
                       1. Extract MP3 from MP4 (if video)
                       2. Transcribe (Voxtral API — diarization + context bias)
                       3. Classify project + correct terminology (Claude CLI)
                       4. Organize into recordings/{project}/{date - name}/
                       5. Synthesize: TLDR, summary, actions, score (Claude CLI)
                       6. Copy synthesis to Obsidian vault
                       7. Upload to Google Drive
```

## Quick Start

```bash
# Install
uv venv && uv pip install -e .

# Set API keys
export MISTRAL_API_KEY="your-key"

# Record
rec start --audio-only    # or: Ctrl+Alt+A
rec stop                  # or: Ctrl+Alt+S

# Manual processing
rec process path/to/recording.mp3
```

## CLI Commands

| Command | Description |
|---------|-------------|
| `rec start [--audio-only\|--video] [--screen NAME]` | Start recording |
| `rec stop` | Stop recording, trigger pipeline |
| `rec status` | Show active recording info |
| `rec clean` | Remove stale state from crashed sessions |
| `rec process PATH` | Manually run pipeline on a file |
| `rec auth` | Google Drive OAuth flow |

## i3 Hotkeys

| Hotkey | Action |
|--------|--------|
| `Ctrl+Alt+A` | Start audio recording |
| `Ctrl+Alt+V` | Start video recording |
| `Ctrl+Alt+S` | Stop recording |

## Project Structure

```
├── config.toml                 # All settings
├── projects.md                 # Project descriptions (for AI classification)
├── templates/                  # Jinja2 output templates
│   ├── synthesis.md.j2
│   └── transcript.md.j2
├── {project}/                  # Per-project metadata (committed)
│   ├── glossary.md             # Domain terms for transcription bias
│   └── scoring.md              # Scoring rubric for synthesis
├── recordings/                 # Output (gitignored)
│   └── {project}/
│       └── {YYYY-MM-DD - name}/
│           ├── rec_*.mp3/.mp4
│           ├── transcript_raw.txt
│           ├── transcript.md
│           └── synthesis.md
├── inbox/                      # Temp active recordings (gitignored)
└── rec/                        # Python package
    ├── cli.py                  # Click CLI entry point
    ├── config.py               # TOML config loader
    ├── recorder.py             # ffmpeg subprocess management
    ├── silence.py              # Silence detection + auto-stop
    ├── transcriber.py          # Voxtral/Mistral API wrapper
    ├── agents.py               # Claude CLI structured output
    ├── processor.py            # Pipeline orchestrator
    └── gdrive.py               # Google Drive sync
```

## Configuration

Edit `config.toml` for:
- Recording defaults (mode, screen, audio sources, bitrate)
- Silence detection thresholds
- AI model selection (transcription + synthesis)
- Obsidian vault path
- Per-project Google Drive folder IDs

## Setup Requirements

- **System**: Linux, X11, PipeWire/PulseAudio, ffmpeg
- **Python**: 3.12+, uv
- **APIs**: `MISTRAL_API_KEY` for transcription, Google Cloud credentials for Drive
- **Tools**: `claude` CLI (Anthropic Max plan) for classification/synthesis

### Google Drive Setup

1. Create a Google Cloud project with Drive API enabled
2. Create OAuth client ID (desktop application)
3. Download credentials to `~/.config/rec/gdrive_credentials.json`
4. Run `rec auth` to complete OAuth flow
5. Set `gdrive_folder_id` per project in `config.toml`
