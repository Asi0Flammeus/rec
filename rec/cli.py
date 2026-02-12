"""Click CLI for the rec recording pipeline."""

from __future__ import annotations

import subprocess
import sys
import time

import click
from rich.console import Console

from rec.config import Config
from rec.recorder import Recorder, load_state, clear_state, pid_alive

console = Console()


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
        return f"{h}h {m:02d}m {s:02d}s"
    return f"{m}m {s:02d}s"


class MutuallyExclusiveOption(click.Option):
    """Click option that is mutually exclusive with another option."""

    def __init__(self, *args, **kwargs):
        self.mutually_exclusive = set(kwargs.pop("mutually_exclusive", []))
        super().__init__(*args, **kwargs)

    def handle_parse_result(self, ctx, opts, args):
        current = self.name in opts and opts[self.name] is not None
        for name in self.mutually_exclusive:
            if name in opts and opts[name] is not None:
                if current:
                    raise click.UsageError(
                        f"--{self.name.replace('_', '-')} is mutually exclusive "
                        f"with --{name.replace('_', '-')}"
                    )
        return super().handle_parse_result(ctx, opts, args)


@click.group()
@click.pass_context
def cli(ctx: click.Context) -> None:
    """rec — Recording-to-Obsidian pipeline."""
    ctx.ensure_object(dict)
    ctx.obj["config"] = Config.load()


@cli.command()
@click.option("--audio-only", is_flag=True, default=False,
              cls=MutuallyExclusiveOption, mutually_exclusive=["video"],
              help="Record audio only.")
@click.option("--video", is_flag=True, default=False,
              cls=MutuallyExclusiveOption, mutually_exclusive=["audio_only"],
              help="Record video with audio.")
@click.option("--screen", default=None, type=str,
              help="xrandr output name for video capture.")
@click.pass_context
def start(ctx: click.Context, audio_only: bool, video: bool, screen: str | None) -> None:
    """Start a new recording session."""
    config: Config = ctx.obj["config"]
    recorder = Recorder(config)

    # Check for existing recording
    existing = recorder.status()
    if existing:
        msg = f"Recording already in progress (PID {existing.pid}, mode: {existing.mode})"
        console.print(f"[bold red]{msg}[/bold red]")
        _notify("Recording Error", msg)
        raise SystemExit(1)

    # Determine mode
    if video:
        mode = "video"
    elif audio_only:
        mode = "audio"
    else:
        mode = config.recording.default_mode

    try:
        if mode == "video":
            state = recorder.start_video(screen)
        else:
            state = recorder.start_audio()
    except RuntimeError as e:
        console.print(f"[bold red]Error:[/bold red] {e}")
        _notify("Recording Error", str(e))
        raise SystemExit(1)

    console.print(f"[bold green]Recording started[/bold green]")
    console.print(f"  Mode:   {state.mode}")
    console.print(f"  PID:    {state.pid}")
    console.print(f"  Output: {state.output_path}")

    _notify("Recording Started", f"Mode: {state.mode}")


@cli.command()
@click.pass_context
def stop(ctx: click.Context) -> None:
    """Stop the current recording session."""
    config: Config = ctx.obj["config"]
    recorder = Recorder(config)

    state = load_state(config)
    if state is None or not pid_alive(state.pid):
        console.print("[yellow]No active recording found.[/yellow]")
        if state is not None:
            clear_state(config)
        _notify("Recording", "No active recording to stop")
        return

    duration = time.time() - state.start_time
    output_path = state.output_path

    console.print("[bold]Stopping recording...[/bold]")
    recorder.stop()

    dur_str = _format_duration(duration)
    console.print(f"[bold green]Recording stopped[/bold green]")
    console.print(f"  Duration: {dur_str}")
    console.print(f"  Output:   {output_path}")

    if duration >= config.recording.min_duration_seconds:
        console.print("[dim]Spawning post-processing...[/dim]")
        subprocess.Popen(
            [sys.executable, "-m", "rec.processor", output_path],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        _notify("Recording Stopped", f"Duration: {dur_str} — processing started")
    else:
        console.print(
            f"[yellow]Recording too short ({dur_str} < "
            f"{config.recording.min_duration_seconds}s), skipping post-processing.[/yellow]"
        )
        _notify("Recording Stopped", f"Duration: {dur_str} — too short, skipped processing")


@cli.command()
@click.pass_context
def status(ctx: click.Context) -> None:
    """Show current recording status."""
    config: Config = ctx.obj["config"]
    recorder = Recorder(config)

    state = recorder.status()
    if state is None:
        console.print("[dim]No active recording.[/dim]")
        return

    duration = time.time() - state.start_time
    console.print(f"[bold green]Recording active[/bold green]")
    console.print(f"  Mode:     {state.mode}")
    console.print(f"  PID:      {state.pid}")
    console.print(f"  Duration: {_format_duration(duration)}")
    console.print(f"  Output:   {state.output_path}")


@cli.command()
@click.pass_context
def clean(ctx: click.Context) -> None:
    """Remove stale state from crashed sessions."""
    config: Config = ctx.obj["config"]

    state = load_state(config)
    if state is None:
        console.print("[dim]No state file found, nothing to clean.[/dim]")
        return

    if pid_alive(state.pid):
        console.print(
            f"[yellow]Recording PID {state.pid} is still alive. "
            f"Use 'rec stop' instead.[/yellow]"
        )
        return

    clear_state(config)
    console.print("[green]Cleaned stale recording state.[/green]")


@cli.command()
@click.argument("path", type=click.Path(exists=True))
def process(path: str) -> None:
    """Manually trigger post-processing pipeline on a file."""
    console.print(f"[dim]Spawning processor for {path}...[/dim]")
    subprocess.Popen(
        [sys.executable, "-m", "rec.processor", path],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    console.print("[green]Processor launched.[/green]")


@cli.command()
@click.pass_context
def auth(ctx: click.Context) -> None:
    """Authenticate with Google Drive."""
    config: Config = ctx.obj["config"]
    try:
        from rec.gdrive import DriveSync
        DriveSync(config).authenticate()
        console.print("[green]Authentication successful.[/green]")
    except ImportError:
        console.print("[yellow]Google Drive module not yet available.[/yellow]")
    except Exception as e:
        console.print(f"[bold red]Authentication failed:[/bold red] {e}")
        raise SystemExit(1)
