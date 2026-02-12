"""Pipeline orchestrator — transcribe, classify, synthesize, archive."""

from __future__ import annotations

import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from rec.config import Config, PROJECT_ROOT


def _notify(title: str, body: str) -> None:
    subprocess.run(
        ["notify-send", "-a", "rec",
         "-h", "string:x-canonical-private-synchronous:rec",
         title, body],
        check=False,
    )


def _format_duration(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}h{m:02d}m{s:02d}s"
    return f"{m}m{s:02d}s"


def _format_timestamp(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


class Pipeline:
    def __init__(self, config: Config | None = None):
        self.config = config or Config.load()
        self.jinja = Environment(
            loader=FileSystemLoader(PROJECT_ROOT / "templates"),
            keep_trailing_newline=True,
        )

    def run(self, input_path: Path) -> None:
        """Run the full post-processing pipeline on a recording."""
        _notify("Processing", f"Starting pipeline for {input_path.name}")

        # Step 1: Extract audio if video
        audio_path = self._extract_audio(input_path)

        # Step 2: Transcribe
        _notify("Processing", "Transcribing audio...")
        from rec.transcriber import Transcriber, load_glossary_terms

        context_bias = load_glossary_terms(self.config)
        transcriber = Transcriber(self.config)
        result = transcriber.transcribe(
            audio_path,
            context_bias=context_bias,
            diarize=self.config.transcription.diarize,
        )

        # Step 3: Classify and correct
        _notify("Processing", "Classifying and correcting transcript...")
        from rec.agents import RecordingAgents

        agents = RecordingAgents(self.config)
        classification = agents.classify_and_correct(result.full_text)

        # Step 4: Create destination directory and move files
        now = datetime.now()
        folder_name = f"{now.strftime('%Y-%m-%d')} - {classification.filename}"
        dest_dir = self.config.project_dir(classification.project) / folder_name
        dest_dir.mkdir(parents=True, exist_ok=True)

        # Move original input file
        dest_input = dest_dir / input_path.name
        shutil.move(str(input_path), str(dest_input))

        # Move extracted audio if it's a separate file
        if audio_path != input_path:
            dest_audio = dest_dir / audio_path.name
            shutil.move(str(audio_path), str(dest_audio))
            audio_path = dest_audio

        _notify("Processing", f"Classified as: {classification.project}")

        # Step 5: Save raw transcript and render transcript.md
        (dest_dir / "transcript_raw.txt").write_text(result.full_text)

        segments_data = [
            {
                "speaker": seg.speaker or "Speaker",
                "text": seg.text,
                "start": _format_timestamp(seg.start),
                "end": _format_timestamp(seg.end),
            }
            for seg in result.segments
        ]

        transcript_md = self.jinja.get_template("transcript.md.j2").render(
            project=classification.project,
            date=now.strftime("%Y-%m-%d"),
            filename=classification.filename,
            duration=_format_duration(result.duration),
            language=result.language,
            segments=segments_data,
        )
        (dest_dir / "transcript.md").write_text(transcript_md)

        # Step 6: Synthesize
        _notify("Processing", "Generating synthesis...")
        synthesis = agents.synthesize(
            classification.corrected_transcript,
            classification.project,
        )

        # Step 7: Render and save synthesis.md
        synthesis_md = self.jinja.get_template("synthesis.md.j2").render(
            project=classification.project,
            date=now.strftime("%Y-%m-%d"),
            filename=classification.filename,
            duration=_format_duration(result.duration),
            tldr=synthesis.tldr,
            summary=synthesis.summary,
            actions=synthesis.actions,
            score=synthesis.score,
            score_reasoning=synthesis.score_reasoning,
            feedback=synthesis.feedback,
        )
        (dest_dir / "synthesis.md").write_text(synthesis_md)

        # Step 8: Copy synthesis to Obsidian vault
        vault_path = self.config.paths.resolve("obsidian_vault")
        if vault_path.exists():
            vault_filename = f"{now.strftime('%Y-%m-%d %H-%M')} - {classification.filename}.md"
            shutil.copy2(str(dest_dir / "synthesis.md"), str(vault_path / vault_filename))
            _notify("Processing", "Synthesis copied to Obsidian vault")

        # Step 9: Append glossary suggestions
        if classification.glossary_suggestions:
            glossary_path = PROJECT_ROOT / classification.project / "glossary.md"
            existing = glossary_path.read_text() if glossary_path.exists() else ""
            existing_terms = {
                line.strip()
                for line in existing.splitlines()
                if line.strip() and not line.strip().startswith("#") and not line.strip().startswith("<!--")
            }
            new_terms = [t for t in classification.glossary_suggestions if t not in existing_terms]
            if new_terms:
                with open(glossary_path, "a") as f:
                    for term in new_terms:
                        f.write(f"\n{term}")

        # Step 10: Google Drive sync
        try:
            from rec.gdrive import DriveSync

            drive = DriveSync(self.config)
            drive.upload_folder(dest_dir, classification.project)
            _notify("Processing", "Uploaded to Google Drive")
        except Exception:
            pass  # Drive sync is optional

        _notify(
            "Processing Complete",
            f"{classification.project}/{folder_name} — Score: {synthesis.score}/10",
        )

    def _extract_audio(self, input_path: Path) -> Path:
        """Extract MP3 from MP4 if input is video, otherwise return as-is."""
        if input_path.suffix.lower() not in (".mp4", ".mkv", ".webm"):
            return input_path

        audio_path = input_path.with_suffix(".mp3")
        _notify("Processing", "Extracting audio from video...")

        subprocess.run(
            ["ffmpeg", "-y", "-i", str(input_path),
             "-vn", "-codec:a", "libmp3lame",
             "-b:a", self.config.recording.audio_bitrate,
             str(audio_path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        return audio_path


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m rec.processor <path>", file=sys.stderr)
        sys.exit(1)

    path = Path(sys.argv[1])
    if not path.exists():
        print(f"File not found: {path}", file=sys.stderr)
        sys.exit(1)

    pipeline = Pipeline()
    try:
        pipeline.run(path)
    except Exception as e:
        _notify("Processing Error", str(e))
        raise
