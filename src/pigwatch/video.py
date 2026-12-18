from contextlib import contextmanager
from pathlib import Path
from subprocess import PIPE, Popen
from tempfile import TemporaryDirectory

import rich_click as click


@contextmanager
def encode_mp4(path, fps):
    """Finalize the MP4 before replacing any previous review."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as folder:
        temp = Path(folder) / "output.mp4"
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
            "-video_size", "640x360", "-framerate", str(fps), "-i", "pipe:0", "-an", "-c:v", "libx264",
            "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(temp)
        ]
        try:
            process = Popen(command, stdin=PIPE)
        except FileNotFoundError:
            raise click.ClickException("Install FFmpeg with libx264 to record or replay video.") from None
        try:
            with process:
                yield process.stdin
        except BrokenPipeError:
            raise click.ClickException("FFmpeg stopped. Check libx264 support and free space.") from None
        if process.returncode:
            raise click.ClickException(f"FFmpeg failed to encode {path.name}")
        temp.replace(path)
