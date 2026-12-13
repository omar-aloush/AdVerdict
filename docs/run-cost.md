# Final batch usage

500 independent requests through `agent.plan`. Offline CPU inference only. No hosted model, API key or paid service is used.
All model outputs are embeddings or OCR strings, so every output-token count is zero. API cost is USD 0 per model; local compute and model downloads are excluded.

Provider | Model | Role | Calls | Input tokens | Output tokens | Total tokens | Tokens per request | Estimated USD | Cache
---|---|---|---:|---:|---:|---:|---:|---:|---
Local ONNX Runtime | all-MiniLM-L6-v2 (Xenova int8) | text embedding | 755 | 102412 | 0 | 102412 | 204.82 | 0 | per-process memo
Local ONNX Runtime | CLIP ViT-B/32 text (Xenova int8) | text embedding | 347 | 9286 | 0 | 9286 | 18.57 | 0 | per-process memo
Local ONNX Runtime | CLIP ViT-B/32 vision (Xenova int8) | image embedding | 333 | 0 | 0 | 0 | 0.00 | 0 | per-process memo
Local ONNX Runtime | RapidOCR 1.4.4 (det + rec) | OCR | 333 | 0 | 0 | 0 | 0.00 | 0 | 0 disk hits
Local FFmpeg | ffmpeg frame decode | frame extraction | 333 | 0 | 0 | 0 | 0.00 | 0 | 2 disk hits
**Total** | | | 2101 | 111698 | 0 | 111698 | 223.40 | 0 |

Estimated cost: USD 0 total and USD 0 per request.
Image encoders and OCR consume pixels, not tokens. CLIP token counts include start and end tokens.
Embedding memos last for one process. The OCR and frame caches live under AV_MODELS and are keyed by the media SHA-256 and timestamp, so a warm rerun reuses them and reports disk hits instead of fresh reads.
Close visual rankings sent to human review: 11. These are review prompts, not proof of creative correctness.
