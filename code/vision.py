"""Offline contrastive inference over original pixels, restricted to served intervals."""

from functools import lru_cache
from pathlib import Path
from collections import Counter
import os, subprocess, hashlib, json, io
import numpy as np
from PIL import Image, ImageOps
import onnxruntime as ort
from tokenizers import Tokenizer

HOME = Path(
    os.environ.get("AV_MODELS", Path(__file__).resolve().parents[1] / ".models")
)
calls = Counter()


@lru_cache(None)
def model(kind):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    return ort.InferenceSession(
        str(HOME / (kind + "_model_quantized.onnx")),
        options,
        providers=["CPUExecutionProvider"],
    )


def embed(kind, inputs):
    calls[kind] += 1
    v = model(kind).run(None, inputs)[0][0]
    return v / np.linalg.norm(v)


@lru_cache(None)
def tokenizer():
    tok = Tokenizer.from_file(str(HOME / "tokenizer.json"))
    tok.enable_truncation(max_length=77)
    return tok


@lru_cache(8192)
def text(s):
    ids = np.array([tokenizer().encode(s).ids], dtype=np.int64)
    calls["tokens"] += ids.size
    data = {"input_ids": ids, "attention_mask": np.ones_like(ids)}
    return embed("text", {v.name: data[v.name] for v in model("text").get_inputs()})


@lru_cache(512)
def digest(path, mtime, size):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def intervals(d):
    return sorted(
        {
            (s["segment_start_ms"], s["segment_end_ms"])
            for s in d["video_segment_metrics"]
        }
    )


@lru_cache(128)
def duration(path):
    return int(
        1000
        * float(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "csv=p=0",
                    str(path),
                ]
            )
        )
    )


def samples(d, root):
    for idx, file in enumerate((d["media_path"] or "").splitlines()):
        path = (root / file).resolve()
        if root not in path.parents:
            raise ValueError("Media outside dataset")
        stat = path.stat()
        h = digest(path, stat.st_mtime_ns, stat.st_size)
        if path.suffix.lower() != ".mp4":
            yield idx, path, h, None
            continue
        for lo, hi in intervals(d) or [(0, duration(path))]:
            if not 0 <= lo < hi:
                raise ValueError("Invalid playback interval")
            for f in (0.12, 0.6) if intervals(d) else (0.04, 0.2, 0.4, 0.6, 0.8, 0.93):
                yield idx, path, h, lo + int((hi - lo) * f)


@lru_cache(1024)
def frame(path, h, t):
    key = hashlib.sha256(f"{h}/{t}/rgb-v2".encode()).hexdigest()
    cache = HOME / "frames"
    cache.mkdir(exist_ok=True)
    file = cache / (key + ".jpg")
    calls["frame_cache" if file.exists() else "frame_extract"] += 1
    if not file.exists():
        if t is not None:
            raw = subprocess.check_output(
                [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-ss",
                    str(t / 1000),
                    "-i",
                    str(path),
                    "-frames:v",
                    "1",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "png",
                    "-",
                ]
            )
            img = Image.open(io.BytesIO(raw))
        else:
            img = Image.open(path)
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((1280, 1280))
        img.save(file, quality=95)
    return file


@lru_cache(1024)
def pixels(file):
    img = ImageOps.pad(
        Image.open(file).convert("RGB"),
        (224, 224),
        method=Image.Resampling.BICUBIC,
        color=(123, 117, 104),
    )
    x = (np.array(img) / 255.0 - [0.48145466, 0.4578275, 0.40821073]) / [
        0.26862954,
        0.26130258,
        0.27577711,
    ]
    return embed(
        "vision", {"pixel_values": x.transpose(2, 0, 1)[None].astype(np.float32)}
    )


@lru_cache(1)
def reader():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(
        intra_op_num_threads=2,
        inter_op_num_threads=1,
        det_limit_side_len=640,
        det_limit_type="max",
    )


@lru_cache(1024)
def ocr(file):
    saved = file.with_suffix(".rapid.json")
    if saved.exists():
        calls["ocr_cache"] += 1
        return json.loads(saved.read_text())
    with Image.open(file) as image:
        height = image.height
    result, _ = reader()(str(file), use_cls=False)
    rows = [
        dict(text=line, top=min(y for x, y in box) / height, confidence=float(conf))
        for box, line, conf in (result or [])
        if conf >= 0.55
    ]
    saved.write_text(json.dumps(rows))
    calls["ocr"] += 1
    return rows


def frames(d, root):
    return [(i, t, frame(path, h, t)) for i, path, h, t in samples(d, root)]


if __name__ == "__main__":
    from evidence import Evidence

    store = Evidence()
    files = set()
    for r in store.read("marketing_requests") + store.read("sample_marketing_requests"):
        for d in store.case(r)["deliveries"]:
            files.update(f for _, _, f in frames(d, store.root))
    print(len(files), "media samples", flush=True)
    for f in sorted(files):
        ocr(f)
    print(calls)
