"""Compatibility import path for the reference FFmpeg video renderer.

The implementation lives in :mod:`engagement_engine.integrations.ffmpeg` so
the optional media dependencies stay isolated from the core package.  This
module keeps the public ``engagement_engine.video`` path stable for callers
and for the production acceptance test.
"""

from __future__ import annotations

from .errors import MediaValidationError
from .integrations.ffmpeg import (
    FfmpegVideoEngine,
    MediaInfo,
    VideoRenderConfig,
    probe_media,
    shape_arabic,
    validate_media,
)

FFmpegVideoEngine = FfmpegVideoEngine
RenderConfig = VideoRenderConfig

__all__ = [
    "FFmpegVideoEngine",
    "FfmpegVideoEngine",
    "MediaInfo",
    "MediaValidationError",
    "RenderConfig",
    "VideoRenderConfig",
    "probe_media",
    "shape_arabic",
    "validate_media",
]
