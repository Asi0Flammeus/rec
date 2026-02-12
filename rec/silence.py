"""Silence monitor — detects prolonged silence and auto-stops recording."""

from __future__ import annotations

import math
import os
import signal
import struct
import subprocess
import sys
import time


def _notify(title: str, body: str, urgency: str = "normal") -> None:
    subprocess.run(
        ["notify-send", "-a", "rec", "-u", urgency,
         "-h", "string:x-canonical-private-synchronous:rec-silence",
         title, body],
        check=False,
    )


def monitor_silence(
    mic_source: str,
    ffmpeg_pid: int,
    threshold_db: float = -40.0,
    warning_seconds: int = 180,
    auto_stop_seconds: int = 600,
) -> None:
    """Monitor mic audio levels, warn on silence, auto-stop on prolonged silence.

    Uses parec to capture raw PCM from the mic source and computes RMS dB
    every second. When consecutive silence exceeds warning_seconds, sends
    a notification. When it exceeds auto_stop_seconds, sends SIGINT to ffmpeg.
    """
    proc = subprocess.Popen(
        ["parec", "--raw", "--channels=1", "--format=s16le", "--rate=8000",
         "-d", mic_source],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    samples_per_second = 8000
    bytes_per_second = samples_per_second * 2  # s16le = 2 bytes per sample
    consecutive_silent = 0
    warned = False

    try:
        while True:
            # Check if ffmpeg is still alive
            try:
                os.kill(ffmpeg_pid, 0)
            except OSError:
                break

            data = proc.stdout.read(bytes_per_second)
            if not data:
                break

            # Compute RMS in dB
            n_samples = len(data) // 2
            if n_samples == 0:
                continue

            samples = struct.unpack(f"<{n_samples}h", data[:n_samples * 2])
            rms = math.sqrt(sum(s * s for s in samples) / n_samples)
            db = 20 * math.log10(rms / 32768.0) if rms > 0 else -100.0

            if db < threshold_db:
                consecutive_silent += 1
            else:
                consecutive_silent = 0
                warned = False

            if consecutive_silent >= auto_stop_seconds:
                _notify(
                    "Auto-stopping recording",
                    f"Silence detected for {auto_stop_seconds // 60}+ minutes",
                    urgency="critical",
                )
                try:
                    os.kill(ffmpeg_pid, signal.SIGINT)
                except OSError:
                    pass
                break

            if consecutive_silent >= warning_seconds and not warned:
                _notify(
                    "Silence detected",
                    f"No audio for {warning_seconds // 60}+ minutes. "
                    f"Auto-stop in {(auto_stop_seconds - warning_seconds) // 60} min.",
                    urgency="normal",
                )
                warned = True

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    import click

    @click.command()
    @click.option("--pid", required=True, type=int, help="ffmpeg PID to monitor")
    @click.option("--source", required=True, help="PulseAudio mic source name")
    @click.option("--threshold", default=-40.0, type=float, help="Silence threshold in dB")
    @click.option("--warning", default=180, type=int, help="Seconds of silence before warning")
    @click.option("--auto-stop", default=600, type=int, help="Seconds of silence before auto-stop")
    def main(pid: int, source: str, threshold: float, warning: int, auto_stop: int) -> None:
        """Monitor silence and auto-stop recording."""
        monitor_silence(
            mic_source=source,
            ffmpeg_pid=pid,
            threshold_db=threshold,
            warning_seconds=warning,
            auto_stop_seconds=auto_stop,
        )

    main()
