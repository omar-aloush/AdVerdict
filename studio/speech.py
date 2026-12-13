"""Local multilingual Whisper. The optional Groq path sends only normalized audio."""

import subprocess
import threading
import wave
from functools import lru_cache
from pathlib import Path

import providers

mutex = threading.Lock()


class MissingSpeechModel(ValueError):
    """The optional local weights are unavailable."""


@lru_cache(maxsize=1)
def engine():
    if not providers.LOCAL_MODEL.is_file():
        raise MissingSpeechModel("Run setup-whisper.sh to install the local model.")
    from pywhispercpp.model import Model

    return Model(
        str(providers.LOCAL_MODEL),
        context_params={"use_gpu": False},
        print_progress=False,
        print_realtime=False,
        print_timestamps=False,
        language="auto",
        no_context=True,
        n_threads=4,
    )


def speech(path, cloud):
    target = Path(path).parent / "normalized.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-format_whitelist",
            "mov,mp3,wav,flac,ogg,aac,matroska,webm",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-t",
            "181",
            "-c:a",
            "pcm_s16le",
            str(target),
        ],
        check=True,
        timeout=30,
        stderr=subprocess.DEVNULL,
    )
    with wave.open(str(target)) as w:
        seconds = w.getnframes() / 16000
    if not 0 < seconds <= 180:
        raise ValueError("Audio must be between 0 and 180 seconds.")
    segments = providers.transcribe(target.read_bytes()) if cloud else None
    source = "Groq Whisper Turbo"
    if segments is None:
        source = "Local Whisper Base" + (" · fallback" if cloud else "")
        with mutex:
            segments = [
                dict(start=s.t0 / 100, end=s.t1 / 100, text=s.text.strip())
                for s in engine().transcribe(str(target))
                if s.text.strip()
            ]
        providers.record(local_audio=1)
    return dict(source=source, segments=segments, duration=seconds)
