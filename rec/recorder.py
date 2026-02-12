"""Audio/video recording via ffmpeg with PulseAudio/PipeWire."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from rec.config import Config

import sys


@dataclass
class ScreenGeometry:
    width: int
    height: int
    x_offset: int
    y_offset: int

    @property
    def ffmpeg_video_size(self) -> str:
        return f"{self.width}x{self.height}"

    @property
    def ffmpeg_grab_offset(self) -> str:
        return f":0.0+{self.x_offset},{self.y_offset}"


@dataclass
class RecordingState:
    mode: str
    pid: int
    silence_pid: int | None
    output_path: str
    start_time: float

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, data: str) -> RecordingState:
        return cls(**json.loads(data))


def _state_path(config: Config) -> Path:
    return config.runtime_dir / "state.json"


def load_state(config: Config) -> RecordingState | None:
    p = _state_path(config)
    if not p.exists():
        return None
    try:
        return RecordingState.from_json(p.read_text())
    except (json.JSONDecodeError, TypeError, KeyError):
        return None


def save_state(state: RecordingState, config: Config) -> None:
    _state_path(config).write_text(state.to_json())


def clear_state(config: Config) -> None:
    p = _state_path(config)
    if p.exists():
        p.unlink()


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _detect_sources(config: Config) -> tuple[str, str]:
    """Detect PulseAudio/PipeWire mic and system monitor sources."""
    result = subprocess.run(
        ["pactl", "list", "short", "sources"],
        capture_output=True, text=True, check=True,
    )

    mic_source = config.recording.mic_source
    system_source = config.recording.system_source

    if mic_source != "auto" and system_source != "auto":
        return mic_source, system_source

    sources = result.stdout.strip().splitlines()
    detected_mic = None
    detected_monitor = None

    for line in sources:
        fields = line.split("\t")
        if len(fields) < 2:
            continue
        name = fields[1]
        if detected_monitor is None and ".monitor" in name:
            detected_monitor = name
        elif detected_mic is None and ".monitor" not in name:
            detected_mic = name

    if mic_source == "auto":
        if detected_mic is None:
            raise RuntimeError("No microphone source detected by pactl")
        mic_source = detected_mic

    if system_source == "auto":
        if detected_monitor is None:
            raise RuntimeError("No monitor source detected by pactl")
        system_source = detected_monitor

    return mic_source, system_source


def _get_screen_geometry(name: str) -> ScreenGeometry:
    """Parse xrandr output to find geometry for a named output."""
    result = subprocess.run(
        ["xrandr", "--query"],
        capture_output=True, text=True, check=True,
    )

    pattern = re.compile(
        rf"^{re.escape(name)}\S*\s+connected\s+(?:primary\s+)?(\d+)x(\d+)\+(\d+)\+(\d+)",
        re.MULTILINE,
    )
    match = pattern.search(result.stdout)
    if not match:
        raise RuntimeError(f"Screen '{name}' not found in xrandr output")

    return ScreenGeometry(
        width=int(match.group(1)),
        height=int(match.group(2)),
        x_offset=int(match.group(3)),
        y_offset=int(match.group(4)),
    )


class Recorder:
    def __init__(self, config: Config | None = None):
        self.config = config or Config.load()

    def _select_screen(self) -> ScreenGeometry:
        return _get_screen_geometry(self.config.recording.default_screen)

    def _timestamp(self) -> str:
        return datetime.now().strftime("%Y-%m-%d_%H-%M-%S")

    def _start_silence_monitor(self, ffmpeg_pid: int, mic_source: str) -> int | None:
        """Spawn silence monitor as a detached subprocess."""
        sc = self.config.silence
        proc = subprocess.Popen(
            [sys.executable, "-m", "rec.silence",
             "--pid", str(ffmpeg_pid),
             "--source", mic_source,
             "--threshold", str(sc.threshold_db),
             "--warning", str(sc.warning_minutes * 60),
             "--auto-stop", str(sc.auto_stop_minutes * 60)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return proc.pid

    def _audio_input_args(self, mic: str, system: str) -> list[str]:
        """Build ffmpeg input args for dual-source audio with amerge."""
        return [
            "-f", "pulse", "-i", mic,
            "-f", "pulse", "-i", system,
            "-filter_complex", "amerge=inputs=2",
            "-ac", "2",
        ]

    def start_audio(self) -> RecordingState:
        """Start audio-only recording to MP3."""
        mic, system = _detect_sources(self.config)
        ts = self._timestamp()
        output = self.config.inbox_dir / f"rec_{ts}.mp3"

        cmd = [
            "ffmpeg", "-y",
            *self._audio_input_args(mic, system),
            "-codec:a", "libmp3lame",
            "-b:a", self.config.recording.audio_bitrate,
            str(output),
        ]

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

        silence_pid = self._start_silence_monitor(proc.pid, mic)

        state = RecordingState(
            mode="audio",
            pid=proc.pid,
            silence_pid=silence_pid,
            output_path=str(output),
            start_time=time.time(),
        )
        save_state(state, self.config)
        return state

    def start_video(self, screen: str | None = None) -> RecordingState:
        """Start video+audio recording to MP4."""
        mic, system = _detect_sources(self.config)
        ts = self._timestamp()
        output = self.config.inbox_dir / f"rec_{ts}.mp4"

        if screen:
            geom = _get_screen_geometry(screen)
        else:
            geom = self._select_screen()

        cmd = [
            "ffmpeg", "-y",
            "-f", "x11grab",
            "-video_size", geom.ffmpeg_video_size,
            "-framerate", "30",
            "-i", geom.ffmpeg_grab_offset,
            *self._audio_input_args(mic, system),
            "-c:v", self.config.recording.video_codec,
            "-preset", self.config.recording.video_preset,
            "-c:a", "aac",
            str(output),
        ]

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

        silence_pid = self._start_silence_monitor(proc.pid, mic)

        state = RecordingState(
            mode="video",
            pid=proc.pid,
            silence_pid=silence_pid,
            output_path=str(output),
            start_time=time.time(),
        )
        save_state(state, self.config)
        return state

    def stop(self) -> RecordingState | None:
        """Stop the active recording gracefully via SIGINT."""
        state = load_state(self.config)
        if state is None:
            return None

        if not pid_alive(state.pid):
            clear_state(self.config)
            return state

        # SIGINT lets ffmpeg finalize the file properly
        os.kill(state.pid, signal.SIGINT)

        # Also stop silence monitor if running
        if state.silence_pid and pid_alive(state.silence_pid):
            os.kill(state.silence_pid, signal.SIGTERM)

        deadline = time.time() + 10
        while time.time() < deadline:
            if not pid_alive(state.pid):
                break
            time.sleep(0.3)
        else:
            # Force kill if still alive after timeout
            try:
                os.kill(state.pid, signal.SIGKILL)
            except OSError:
                pass

        clear_state(self.config)
        return state

    def status(self) -> RecordingState | None:
        """Return current recording state, or None if not recording."""
        state = load_state(self.config)
        if state is None:
            return None
        if not pid_alive(state.pid):
            clear_state(self.config)
            return None
        return state
