"""TOML config loader with dataclass mapping."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class RecordingConfig:
    default_mode: str = "audio"
    default_screen: str = "eDP"
    audio_format: str = "mp3"
    audio_bitrate: str = "128k"
    video_codec: str = "libx264"
    video_preset: str = "ultrafast"
    mic_source: str = "auto"
    system_source: str = "auto"
    min_duration_seconds: int = 5


@dataclass
class SilenceConfig:
    threshold_db: int = -40
    warning_minutes: int = 3
    auto_stop_minutes: int = 10


@dataclass
class TranscriptionConfig:
    model: str = "mistral-large-latest"
    diarize: bool = True


@dataclass
class AgentsConfig:
    model: str = "sonnet"


@dataclass
class PathsConfig:
    obsidian_vault: str = "~/vaultsync/nondual-mind/References/Generative Notes"
    gdrive_credentials: str = "~/.config/rec/gdrive_credentials.json"
    gdrive_token: str = "~/.config/rec/gdrive_token.json"

    def resolve(self, key: str) -> Path:
        return Path(getattr(self, key)).expanduser()


@dataclass
class ProjectConfig:
    gdrive_folder_id: str = ""


@dataclass
class Config:
    recording: RecordingConfig = field(default_factory=RecordingConfig)
    silence: SilenceConfig = field(default_factory=SilenceConfig)
    transcription: TranscriptionConfig = field(default_factory=TranscriptionConfig)
    agents: AgentsConfig = field(default_factory=AgentsConfig)
    paths: PathsConfig = field(default_factory=PathsConfig)
    projects: dict[str, ProjectConfig] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path | None = None) -> Config:
        path = path or PROJECT_ROOT / "config.toml"
        with open(path, "rb") as f:
            raw = tomllib.load(f)

        projects = {}
        for name, data in raw.get("projects", {}).items():
            projects[name] = ProjectConfig(**data)

        return cls(
            recording=RecordingConfig(**raw.get("recording", {})),
            silence=SilenceConfig(**raw.get("silence", {})),
            transcription=TranscriptionConfig(**raw.get("transcription", {})),
            agents=AgentsConfig(**raw.get("agents", {})),
            paths=PathsConfig(**raw.get("paths", {})),
            projects=projects,
        )

    @property
    def runtime_dir(self) -> Path:
        import os
        base = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "rec"
        base.mkdir(parents=True, exist_ok=True)
        return base

    @property
    def inbox_dir(self) -> Path:
        d = PROJECT_ROOT / "inbox"
        d.mkdir(exist_ok=True)
        return d

    @property
    def recordings_dir(self) -> Path:
        d = PROJECT_ROOT / "recordings"
        d.mkdir(exist_ok=True)
        return d

    def project_dir(self, name: str) -> Path:
        d = self.recordings_dir / name
        d.mkdir(parents=True, exist_ok=True)
        return d

    def project_names(self) -> list[str]:
        return list(self.projects.keys())
