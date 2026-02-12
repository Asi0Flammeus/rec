"""Claude CLI agent wrappers for classification and synthesis."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from rec.config import Config, PROJECT_ROOT


@dataclass
class ClassificationResult:
    project: str
    filename: str
    corrected_transcript: str
    glossary_suggestions: list[str]


@dataclass
class SynthesisResult:
    tldr: str
    summary: str
    actions: list[str]
    score: int
    score_reasoning: str
    feedback: str


def _run_claude(system_prompt: str, user_prompt: str, schema: dict, model: str) -> dict:
    """Run a Claude CLI subprocess with structured JSON output."""
    schema_json = json.dumps(schema)
    result = subprocess.run(
        [
            "claude", "-p",
            "--output-format", "json",
            "--json-schema", schema_json,
            "--system-prompt", system_prompt,
            "--model", model,
        ],
        input=user_prompt,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Claude CLI failed (rc={result.returncode}): {result.stderr}")
    response = json.loads(result.stdout)
    return json.loads(response["result"])


CLASSIFICATION_SCHEMA = {
    "type": "object",
    "properties": {
        "project": {
            "type": "string",
            "description": "Project name matching one of the defined projects",
        },
        "filename": {
            "type": "string",
            "description": "Concise descriptive filename, lowercase with hyphens",
        },
        "corrected_transcript": {
            "type": "string",
            "description": "Full transcript with terminology corrections applied",
        },
        "glossary_suggestions": {
            "type": "array",
            "items": {"type": "string"},
            "description": "New domain terms to add to glossary",
        },
    },
    "required": ["project", "filename", "corrected_transcript", "glossary_suggestions"],
}

SYNTHESIS_SCHEMA = {
    "type": "object",
    "properties": {
        "tldr": {"type": "string"},
        "summary": {"type": "string"},
        "actions": {"type": "array", "items": {"type": "string"}},
        "score": {"type": "integer", "minimum": 1, "maximum": 10},
        "score_reasoning": {"type": "string"},
        "feedback": {"type": "string"},
    },
    "required": ["tldr", "summary", "actions", "score", "score_reasoning", "feedback"],
}


class RecordingAgents:
    """Agent wrappers for transcript classification and synthesis."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.projects_md = (PROJECT_ROOT / "projects.md").read_text()
        self.glossaries = self._load_glossaries()

    def _load_glossaries(self) -> str:
        parts: list[str] = []
        for name in self.config.project_names():
            path = PROJECT_ROOT / name / "glossary.md"
            if path.exists():
                parts.append(f"## {name}\n{path.read_text()}")
        return "\n\n".join(parts)

    def classify_and_correct(self, transcript: str) -> ClassificationResult:
        """Classify transcript into a project and correct domain terminology."""
        system_prompt = (
            "You are an assistant that classifies audio recording transcripts "
            "into projects and corrects domain-specific terminology. Given a "
            "transcript and project descriptions, determine which project the "
            "recording belongs to, suggest a concise descriptive filename "
            "(lowercase, hyphens, no extension, max 5 words), fix any "
            "domain-specific terminology errors using the provided glossaries, "
            "and suggest new glossary terms that appeared in the recording but "
            "aren't in any glossary yet."
        )
        user_prompt = (
            f"{transcript}\n\n---\n\nPROJECTS:\n{self.projects_md}"
            f"\n\n---\n\nGLOSSARIES:\n{self.glossaries}"
        )
        data = _run_claude(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=CLASSIFICATION_SCHEMA,
            model=self.config.agents.model,
        )
        return ClassificationResult(
            project=data["project"],
            filename=data["filename"],
            corrected_transcript=data["corrected_transcript"],
            glossary_suggestions=data["glossary_suggestions"],
        )

    def synthesize(self, corrected_transcript: str, project_name: str) -> SynthesisResult:
        """Generate a synthesis with summary, actions, and quality score."""
        scoring_path = PROJECT_ROOT / project_name / "scoring.md"
        scoring_md = scoring_path.read_text()

        system_prompt = (
            "You are an assistant that creates professional syntheses of audio "
            "recording transcripts. Generate a concise TLDR (1-2 sentences), "
            "a detailed summary with key points, actionable items extracted "
            "from the content, and a quality score based on the provided "
            "scoring criteria. Be specific and actionable."
        )
        user_prompt = (
            f"{corrected_transcript}\n\n---\n\nSCORING CRITERIA:\n{scoring_md}"
        )
        data = _run_claude(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=SYNTHESIS_SCHEMA,
            model=self.config.agents.model,
        )
        return SynthesisResult(
            tldr=data["tldr"],
            summary=data["summary"],
            actions=data["actions"],
            score=data["score"],
            score_reasoning=data["score_reasoning"],
            feedback=data["feedback"],
        )
