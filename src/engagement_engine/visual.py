"""Frame-level visual QA for rendered videos.

The audit does not guess from the plan alone. It extracts real frames from the
MP4 and checks luminance, non-blank content, temporal change, and bright
content inside the platform's unsafe margins. This catches accidental blank
scenes, frozen renders and text sliding under Shorts/TikTok UI.
"""

from __future__ import annotations

import io
import shutil
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageFilter, ImageStat

try:
    import imageio_ffmpeg
except ImportError:  # optional when a system ffmpeg path is provided
    imageio_ffmpeg = None

from .errors import MediaValidationError
from .models import EngagementPlan, StrictModel, utcnow
from .video import probe_media


class VisualAuditError(MediaValidationError):
    """The visual audit could not measure the video."""


PLATFORM_MARGINS = {
    "shorts": (0.14, 0.25, 0.06),
    "tiktok": (0.16, 0.30, 0.08),
    "reels": (0.16, 0.28, 0.08),
}


class VisualAuditConfig(StrictModel):
    max_frames: int = 16
    min_mean_luma: float = 8.0
    min_luma_std: float = 4.0
    min_ink_ratio: float = 0.0004
    min_motion_mean_diff: float = 0.35
    max_safe_zone_ink_ratio: float = 0.02
    safe_top_pct: float = 0.14
    safe_bottom_pct: float = 0.25
    safe_side_pct: float = 0.06
    frame_timeout_s: float = 60.0


def visual_config_for_platform(platform: str) -> VisualAuditConfig:
    try:
        top, bottom, side = PLATFORM_MARGINS[platform]
    except KeyError as exc:
        raise ValueError(f"unknown platform: {platform}") from exc
    return VisualAuditConfig(
        safe_top_pct=top, safe_bottom_pct=bottom, safe_side_pct=side
    )


class FrameMetric(StrictModel):
    timestamp_s: float
    scene: str
    mean_luma: float
    luma_std: float
    ink_ratio: float
    edge_ratio: float
    safe_zone_ink_ratio: float
    motion_mean_diff: float | None = None


class VisualCheck(StrictModel):
    code: str
    passed: bool
    blocking: bool
    detail: str


class VisualAuditReport(StrictModel):
    video_path: str
    passed: bool
    score: float
    checks: list[VisualCheck]
    frames: list[FrameMetric]
    evaluated_at: Any = utcnow()


class VisualAuditor:
    def __init__(
        self,
        config: VisualAuditConfig | None = None,
        *,
        ffmpeg_exe: str | None = None,
    ) -> None:
        self.config = config or VisualAuditConfig()
        if ffmpeg_exe:
            self.ffmpeg_exe = ffmpeg_exe
        elif imageio_ffmpeg is not None:
            self.ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        else:
            self.ffmpeg_exe = shutil.which("ffmpeg") or "ffmpeg"

    def audit(
        self,
        video_path: str | Path,
        plan: EngagementPlan,
        *,
        timestamps: list[float] | None = None,
        images: list[Image.Image] | None = None,
    ) -> VisualAuditReport:
        path = Path(video_path)
        if not path.exists():
            raise VisualAuditError(f"video not found: {path}")
        info = probe_media(path, ffmpeg_exe=self.ffmpeg_exe)
        duration = info.duration_s or plan.pacing.duration_s
        chosen = timestamps or self._timestamps(plan, duration)
        if images is not None:
            if len(images) != len(chosen):
                raise VisualAuditError("images and timestamps must have equal length")
            frames = list(images)
        else:
            frames = [self.extract_frame(path, timestamp) for timestamp in chosen]
        metrics: list[FrameMetric] = []
        previous: Image.Image | None = None
        for timestamp, image in zip(chosen, frames, strict=True):
            metric = self._metric(
                image,
                timestamp,
                self._scene_name(plan, timestamp),
                previous,
            )
            metrics.append(metric)
            previous = image
        checks = self._checks(metrics)
        passed = all(check.passed or not check.blocking for check in checks)
        score = (
            sum(1 for check in checks if check.passed) / len(checks) if checks else 0.0
        )
        report = VisualAuditReport(
            video_path=str(path),
            passed=passed,
            score=round(score, 4),
            checks=checks,
            frames=metrics,
        )
        return report

    def extract_frame(self, video_path: str | Path, timestamp: float) -> Image.Image:
        command = [
            self.ffmpeg_exe,
            "-v",
            "error",
            "-ss",
            f"{max(0.0, timestamp):.3f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-",
        ]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                timeout=self.config.frame_timeout_s,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise VisualAuditError(f"cannot extract frame: {exc}") from exc
        if result.returncode != 0 or not result.stdout:
            raise VisualAuditError(
                f"cannot extract frame at {timestamp:.2f}s: "
                f"{result.stderr.decode('utf-8', errors='replace')[-300:]}"
            )
        try:
            return Image.open(io.BytesIO(result.stdout)).convert("RGB")
        except Exception as exc:
            raise VisualAuditError(f"frame is not a valid image: {exc}") from exc

    def _timestamps(self, plan: EngagementPlan, duration: float) -> list[float]:
        scenes = plan.pacing.scenes
        if not scenes:
            return [0.0]
        if len(scenes) > self.config.max_frames:
            step = (len(scenes) - 1) / (self.config.max_frames - 1)
            selected = [
                scenes[round(index * step)] for index in range(self.config.max_frames)
            ]
        else:
            selected = scenes
        timestamps: list[float] = []
        for scene in selected:
            offset = min(0.2, max(0.02, (scene.end_s - scene.start_s) * 0.2))
            value = min(max(0.0, duration - 0.1), scene.start_s + offset)
            if value >= 0:
                timestamps.append(round(value, 3))
        if not timestamps:
            timestamps = [min(duration / 2, 0.1)]
        return timestamps

    def _scene_name(self, plan: EngagementPlan, timestamp: float) -> str:
        for scene in plan.pacing.scenes:
            if scene.start_s <= timestamp < scene.end_s:
                return scene.purpose.value
        return "unknown"

    def _metric(
        self,
        image: Image.Image,
        timestamp: float,
        scene: str,
        previous: Image.Image | None,
    ) -> FrameMetric:
        luma = image.convert("L")
        histogram = luma.histogram()
        total = max(1, luma.width * luma.height)
        stat = ImageStat.Stat(luma)
        ink = sum(histogram[180:]) / total
        edges = luma.filter(ImageFilter.FIND_EDGES).histogram()
        edge_ratio = sum(edges[40:]) / total
        motion = None
        if previous is not None:
            difference = ImageChops.difference(previous.convert("L"), luma)
            motion = ImageStat.Stat(difference).mean[0]
        return FrameMetric(
            timestamp_s=timestamp,
            scene=scene,
            mean_luma=round(stat.mean[0], 3),
            luma_std=round(stat.stddev[0], 3),
            ink_ratio=round(ink, 6),
            edge_ratio=round(edge_ratio, 6),
            safe_zone_ink_ratio=round(self._safe_zone_ink_ratio(image), 6),
            motion_mean_diff=round(motion, 3) if motion is not None else None,
        )

    def _safe_zone_ink_ratio(self, image: Image.Image) -> float:
        width, height = image.size
        top = int(height * self.config.safe_top_pct)
        bottom = int(height * (1 - self.config.safe_bottom_pct))
        side = int(width * self.config.safe_side_pct)
        zones = [
            (0, 0, width, top),
            (0, bottom, width, height),
            (0, top, side, bottom),
            (width - side, top, width, bottom),
        ]
        unsafe_pixels = 0
        total = 0
        for box in zones:
            region = image.crop(box).convert("L")
            histogram = region.histogram()
            unsafe_pixels += sum(histogram[220:])
            total += region.width * region.height
        return unsafe_pixels / max(1, total)

    def _checks(self, metrics: list[FrameMetric]) -> list[VisualCheck]:
        if not metrics:
            return [
                VisualCheck(
                    code="frame_extraction",
                    passed=False,
                    blocking=True,
                    detail="no frames were measured",
                )
            ]
        checks: list[VisualCheck] = []
        blank = [
            frame
            for frame in metrics
            if frame.mean_luma < self.config.min_mean_luma
            or frame.luma_std < self.config.min_luma_std
        ]
        checks.append(
            VisualCheck(
                code="non_blank_frames",
                passed=not blank,
                blocking=True,
                detail=(
                    "all sampled frames contain visible content"
                    if not blank
                    else f"{len(blank)} blank/low-contrast frames"
                ),
            )
        )
        no_ink = [
            frame for frame in metrics if frame.ink_ratio < self.config.min_ink_ratio
        ]
        checks.append(
            VisualCheck(
                code="visible_content",
                passed=not no_ink,
                blocking=True,
                detail=(
                    "text/graphics ink is visible in every sampled frame"
                    if not no_ink
                    else f"no ink in {len(no_ink)} frames"
                ),
            )
        )
        motions = [
            frame.motion_mean_diff
            for frame in metrics
            if frame.motion_mean_diff is not None
        ]
        best_motion = max(motions) if motions else 0.0
        checks.append(
            VisualCheck(
                code="temporal_motion",
                passed=best_motion >= self.config.min_motion_mean_diff,
                blocking=True,
                detail=f"max inter-frame difference={best_motion:.3f}",
            )
        )
        unsafe = [
            frame
            for frame in metrics
            if frame.safe_zone_ink_ratio > self.config.max_safe_zone_ink_ratio
        ]
        checks.append(
            VisualCheck(
                code="safe_zone_clear",
                passed=not unsafe,
                blocking=True,
                detail=(
                    "no bright content in top/bottom/side unsafe margins"
                    if not unsafe
                    else f"{len(unsafe)} frames have content in unsafe margins"
                ),
            )
        )
        distorted = [frame for frame in metrics if frame.edge_ratio > 0.35]
        checks.append(
            VisualCheck(
                code="no_excessive_edges",
                passed=not distorted,
                blocking=False,
                detail=(
                    "edge density is within bounds"
                    if not distorted
                    else f"{len(distorted)} frames are visually crowded"
                ),
            )
        )
        return checks
