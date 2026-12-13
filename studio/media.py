import base64
import io
import json
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageOps, ImageStat

from providers import generate
from speech import MissingSpeechModel, speech


def analyze(blob, suffix, online, cloud_audio=False):
    is_video = suffix in (".mov", ".mp4")
    audio_only = suffix in (".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac", ".webm")
    audio = None
    missing_model = False
    route = []
    w = h = 0
    samples = []

    def frame(img, t):
        if img.width * img.height > 24000000:
            raise ValueError("Maximum image size is 24 MP.")
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((640, 640))
        avg = ImageStat.Stat(img.convert("L")).mean[0]
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80)
        samples.append(
            dict(
                seconds=round(t, 2),
                brightness=round(avg),
                jpeg=base64.b64encode(buf.getvalue()).decode(),
            )
        )

    if is_video or audio_only:
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / ("clip" + suffix)
            file.write_bytes(blob)
            args = [
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-format_whitelist",
                "mov,mp3,wav,flac,ogg,aac,matroska,webm",
            ]
            info = json.loads(
                subprocess.check_output(
                    [
                        "ffprobe",
                        *args,
                        "-show_entries",
                        "format=duration:stream=width,height,codec_type",
                        "-of",
                        "json",
                        str(file),
                    ],
                    timeout=10,
                    stderr=subprocess.DEVNULL,
                )
            )
            duration = float(info["format"]["duration"])
            if not 0 < duration <= 180:
                raise ValueError("Use a video up to three minutes.")
            if any(x.get("codec_type") == "audio" for x in info["streams"]):
                try:
                    audio = speech(file, cloud_audio)
                except MissingSpeechModel:
                    if audio_only:
                        raise
                    missing_model = True
            elif audio_only:
                raise ValueError("No audio track.")
            if is_video:
                stream = next(x for x in info["streams"] if "width" in x)
                w, h = stream["width"], stream["height"]
                if w * h > 10000000:
                    raise ValueError("Video exceeds 10 MP per frame.")
                for f in (0.02, 0.16, 0.4, 0.65, 0.9):
                    t = duration * f
                    pixels = subprocess.check_output(
                        [
                            "ffmpeg",
                            *args,
                            "-ss",
                            str(t),
                            "-i",
                            str(file),
                            "-frames:v",
                            "1",
                            "-vf",
                            "scale=640:640:force_original_aspect_ratio=decrease",
                            "-f",
                            "image2pipe",
                            "-vcodec",
                            "mjpeg",
                            "-",
                        ],
                        timeout=12,
                        stderr=subprocess.DEVNULL,
                    )
                    if pixels:
                        frame(Image.open(io.BytesIO(pixels)), t)
    else:
        img = Image.open(io.BytesIO(blob), formats=["JPEG", "PNG", "WEBP"])
        w, h = img.size
        duration = None
        frame(img, 0)
    if not samples and not audio:
        raise ValueError("No decodable media.")
    note = (
        "Local preview. Luma measures brightness on a 0–255 scale."
        if samples
        else "Review the transcript against the original audio."
    )
    if is_video and not audio and not missing_model:
        note += " No audio track."
    if online:
        transcript = (
            json.dumps(audio["segments"], ensure_ascii=False)[:4500]
            if audio
            else "No audio provided."
        )
        note = (
            generate(
                "Inspect this ad. Distinguish visible and spoken claims. Identify the hook, product, offer, CTA and one controlled improvement. Cite only supplied timestamps. Transcript: "
                + transcript,
                samples,
                complex_task=True,
                log=route,
            )
            or note
        )
    if missing_model:
        note += " Audio was not transcribed. Run ./setup-whisper.sh for local speech recognition."
    return dict(
        width=w, height=h, duration=duration, frames=samples, note=note, audio=audio, route=route
    )
