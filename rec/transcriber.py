"""Voxtral transcription wrapper with glossary-based context bias."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from rec.config import Config, PROJECT_ROOT


@dataclass
class TranscriptSegment:
    speaker: str
    text: str
    start: float
    end: float


@dataclass
class TranscriptionResult:
    full_text: str
    segments: list[TranscriptSegment]
    language: str
    duration: float


def load_glossary_terms(config: Config) -> list[str]:
    """Load domain terms from all project glossary files for context bias."""
    terms: set[str] = set()
    for name in config.project_names():
        glossary = PROJECT_ROOT / name / "glossary.md"
        if not glossary.exists():
            continue
        for line in glossary.read_text().splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith("<!--"):
                continue
            terms.add(stripped)
    return sorted(terms)[:100]


class Transcriber:
    """Mistral audio transcription client."""

    def __init__(self, config: Config) -> None:
        api_key = os.environ.get("MISTRAL_API_KEY")
        if not api_key:
            raise RuntimeError(
                "MISTRAL_API_KEY environment variable is not set. "
                "Export it before running transcription."
            )
        from mistralai import Mistral

        self.config = config
        self.client = Mistral(api_key=api_key)

    def transcribe(
        self,
        audio_path: Path,
        context_bias: list[str] | None = None,
        diarize: bool = True,
    ) -> TranscriptionResult:
        """Transcribe an audio file via the Mistral API."""
        audio_bytes = audio_path.read_bytes()

        response = self.client.audio.transcriptions.complete(
            model=self.config.transcription.model,
            file={"file_name": audio_path.name, "content": audio_bytes},
            diarize=diarize,
            timestamp_granularities=["segment"],
            context_bias=context_bias or [],
        )

        segments: list[TranscriptSegment] = []
        if response.segments:
            for seg in response.segments:
                segments.append(
                    TranscriptSegment(
                        speaker=getattr(seg, "speaker", "") or "",
                        text=seg.text,
                        start=seg.start,
                        end=seg.end,
                    )
                )

        language = getattr(response, "language", None) or "auto"
        duration = segments[-1].end if segments else 0.0

        return TranscriptionResult(
            full_text=response.text,
            segments=segments,
            language=language,
            duration=duration,
        )
