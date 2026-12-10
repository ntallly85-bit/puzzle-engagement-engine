# AGENTS.md

Repository memory for agents working on this codebase.

## What this repo is

Standalone Python engine that plans, gates, repairs and learns engagement for short-form Arabic puzzle videos. It is an independent repository; it integrates with Puzzle Studio engines through protocols, not by importing them.

## Commands

```bash
uv sync --dev
uv run pytest
uv run pytest --cov=engagement_engine --cov-report=term-missing --cov-fail-under=90
uv run pytest tests/test_video_acceptance.py -q
uv run engagement demo --data-dir data --out-dir out
uv run engagement demo --data-dir data --out-dir out --video
uvx ruff check src tests
uvx ruff format src tests
```

## Layout

- `src/engagement_engine/config.py` — every threshold; add new limits here.
- `models.py` — Pydantic models with `extra="forbid"` and `validate_assignment=True`.
- `text.py` — Arabic normalization, wrapping, WCAG contrast.
- `copy_library.py` — Arabic hook/share/comment variants and rotation.
- `planner.py` — builds `EngagementPlan`.
- `gates.py` — 11 checks; each returns `GateCheck`.
- `repair.py` — mechanical repairs only; never invents content.
- `learning.py` — performance reports, suggestions, strategy versions.
- `engine.py` — orchestration; `build_local_engine` assembles reference adapters.
- `integrations/protocols.py` — contracts for Puzzle Studio engines.
- `integrations/defaults.py` — local reference adapters.
- `integrations/ffmpeg.py` — reference MP4 renderer with Arabic text, synthesized AAC audio, platform-safe margins, motion graphics, media probing and validation.
- `integrations/http.py` — stdlib HTTP client with timeout, response cap, bounded retries, and credential redaction.
- `integrations/puzzle_studio.py` — production HTTP adapters for every Puzzle Studio engine and `build_remote_engine`.
- `verification.py` — structural solution verification and signed local ledger.
- `analytics.py` — YouTube Analytics, TikTok, Instagram, CSV, and composite sources.
- `publishing.py` — real YouTube/TikTok/Instagram clients, dry-run receipts, and persistent scheduler.
- `voice.py` — Arabic voiceover script, Edge/command TTS, WAV normalization/mixing, voiceover video engine.
- `visual.py` — real-frame visual audit and platform-safe visual config.
- `video.py` — stable public import path for `FfmpegVideoEngine`, `probe_media`, `validate_media`, `MediaInfo`.
- `assets/` — bundled Amiri Arabic font and OFL license.
- `tests/` — real code paths; no mocks.

## Invariants

1. A video is approved only if `QualityGateReport.passed` is true, `RenderResult.rendered` is true, and any configured visual audit passes. Optional QA failure also blocks.
2. Hook challenge must be visible by `hook_window_ms` (2000ms).
3. Silent viewing must be fully understandable without audio.
4. `solution_verified` must be true before planning; `accepted_answers` must contain the shown answer.
5. Unfair debate triggers are dropped, never included.
6. Missing analytics values are excluded, never imputed.
7. Strategy suggestions must not affect channel identity.
8. Repair must not hide a blocking failure. If it cannot fix it, return `blocked`.
9. Pydantic models validate on assignment; shifting scenes must construct valid `Scene` objects rather than assigning `start_s` before `end_s`.
10. A rendered MP4 is adopted only after `validate_media` passes. Write to `.*.part.mp4`, then `os.replace` to the final name; delete the partial on any failure. Never overwrite an existing output unless `overwrite=True`.
11. A puzzle is not planned unless `verify_solution` returns `verified=true`; the ledger records digest and HMAC signature.
12. A remote adapter must not invent missing data. Missing or malformed JSON is an error, never a default success.
13. Platform credentials stay in environment variables or a secret manager; URLs in errors must redact tokens, keys, and access tokens.
14. Publishing must not claim success without a platform response; dry-run receipts are distinct from published receipts.

## Arabic content notes

- `normalize_for_match` strips diacritics, tatweel, punctuation, and folds alef/ya/ta-marbuta for comparisons.
- `wrap_text` counts characters without spaces; the legibility gate uses `longest_line_chars`.
- Hook/share/comment copy lives in `copy_library.py`. Add variants there and keep them short.
- Safe zones: top 14%, bottom 25%, sides 6% (Shorts UI protection).

## Adding a gate

1. Add a `_check` method in `gates.py` returning `self._check(check_id, issues, warnings, plan)`.
2. Add the id to `ALL_CHECK_IDS` in `config.py`.
3. Decide whether it belongs in `DEFAULT_BLOCKING_CHECKS`.
4. Add title/remediation in `_TITLES` / `_REMEDIATION`.
5. Add a repair path only if it is mechanical and cannot invent content.
6. Add tests for pass, fail, warn, and blocking behavior.

## Adding a performance dimension

1. Extend `_dimension(...)` calls in `PerformanceLearning.report`.
2. Keep `sufficient` tied to `config.learning_min_sample`.
3. Do not change suggestion logic to use insufficient samples.

## Production adapters

- `build_remote_engine(PuzzleStudioSettings(...), data_dir)` wires all HTTP adapters. The HTTP contract is documented in `docs/production-integrations.md`.
- `build_local_engine(..., render_video=True, visual_audit=True)` gives a full local path with a real MP4 and frame audit.
- `voice.py` defaults to Edge TTS when `edge-tts` is installed; `CommandTTSProvider` is the dependency-free escape hatch.
- `publishing.py` has `--dry-run` and a persistent queue. Instagram requires a public HTTPS `video_url`; local files are not uploaded by the Graph client.

## Notes on adapters

- `ManifestVideoEngine` writes a render manifest JSON, not an MP4. Do not describe it as a real video renderer.
- `FfmpegVideoEngine` in `integrations/ffmpeg.py` renders a real MP4 (H.264 + AAC). It uses the bundled `imageio-ffmpeg` binary, so no system ffmpeg is required.
- `FfmpegVideoEngine(include_audio=False)` produces a silent MP4; default is audio on with an ambient bed plus cues, so there is no long silent stretch.
- `audio_path` accepts an external voice/music file after probing; `overwrite=True` is the only way to replace an existing final file.
- Arabic text prefers Pillow + `libraqm` with `direction="rtl"` and `language="ar"`; it falls back to `arabic-reshaper` + `bidi` when raqm is unavailable. Text is auto-fitted; if it cannot fit safely, rendering fails instead of clipping.
- `tests/test_video_renderer.py` verifies the MP4 contains both a video stream and an AAC audio stream and that ffmpeg can decode them.
- `tests/test_video_acceptance.py` renders a real 1080x1920 Arabic puzzle, checks duration/fps/codecs/decoding, audio loudness and silence gaps, and non-blank frames.
- `tests/test_video_failures.py` covers missing/failed ffmpeg, timeout, bad audio, corrupt/empty MP4, wrong resolution/fps/codec, permissions, Arabic filenames, long text, bad timelines and partial cleanup.
- `StaticPuzzleCatalog` verifies by the `solution_verified` flag; production adapters should call the real puzzle verifier.
- `JsonAnalyticsEngine` reads `data/performance/records.jsonl`.
