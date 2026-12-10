"""Small, dependency-free production renderer backed by the FFmpeg CLI."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from .models import EngagementPlan, RenderResult, ScenePurpose


class FFmpegVideoEngine:
    """Render an :class:`EngagementPlan` into a validated vertical MP4.

    The renderer intentionally uses the system FFmpeg binary rather than a
    Python media wrapper. This keeps the adapter usable on Linux, Windows and
    Android/Termux where FFmpeg is commonly installed independently.
    """

    def __init__(
        self,
        output_dir: str | Path,
        *,
        width: int = 1080,
        height: int = 1920,
        fps: int = 30,
        font_file: str | Path | None = None,
        ffmpeg_bin: str = "ffmpeg",
        ffprobe_bin: str = "ffprobe",
    ) -> None:
        if width / height != 9 / 16:
            raise ValueError("FFmpegVideoEngine requires a 9:16 canvas")
        if fps < 1:
            raise ValueError("fps must be positive")
        self.output_dir = Path(output_dir)
        self.width = width
        self.height = height
        self.fps = fps
        self.font_file = str(font_file or self._default_font())
        self.ffmpeg_bin = ffmpeg_bin
        self.ffprobe_bin = ffprobe_bin

    @staticmethod
    def _default_font() -> Path:
        candidates = (
            "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansArabic-CondensedSemiBold.ttf",
            "C:/Windows/Fonts/arial.ttf",
        )
        for candidate in candidates:
            if Path(candidate).exists():
                return Path(candidate)
        return Path("NotoSansArabic-Regular.ttf")

    def render(self, plan: EngagementPlan) -> RenderResult:
        if shutil.which(self.ffmpeg_bin) is None:
            return RenderResult(rendered=False, message="ffmpeg executable not found")
        if not Path(self.font_file).exists():
            return RenderResult(
                rendered=False, message=f"Arabic font not found: {self.font_file}"
            )

        self.output_dir.mkdir(parents=True, exist_ok=True)
        output = self.output_dir / f"{plan.plan_id}.mp4"
        probe_path = self.output_dir / f"{plan.plan_id}.ffprobe.json"
        manifest_path = self.output_dir / f"{plan.plan_id}.render.json"

        with tempfile.TemporaryDirectory(prefix="engagement-render-") as temp:
            text_files = self._write_text_files(plan, Path(temp))
            filter_graph = self._filter_graph(plan, text_files)
            command = [
                self.ffmpeg_bin,
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"color=c=0x10152b:s={self.width}x{self.height}:r={self.fps}:d={plan.pacing.duration_s}",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency=660:sample_rate=44100:duration={plan.pacing.duration_s}",
                "-filter_complex",
                filter_graph,
                "-map",
                "[vout]",
                "-map",
                "1:a",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "28",
                "-pix_fmt",
                "yuv420p",
                "-r",
                str(self.fps),
                "-c:a",
                "aac",
                "-b:a",
                "96k",
                "-shortest",
                str(output),
            ]
            try:
                completed = subprocess.run(
                    command,
                    check=False,
                    capture_output=True,
                    text=True,
                )
            except OSError as exc:
                return RenderResult(rendered=False, message=f"ffmpeg failed to start: {exc}")

        if completed.returncode != 0 or not output.exists():
            detail = (completed.stderr or completed.stdout)[-1500:]
            return RenderResult(rendered=False, message=f"ffmpeg render failed: {detail}")

        probe = self._probe(output)
        if probe is None:
            return RenderResult(rendered=False, message="ffprobe could not validate MP4")
        probe_path.write_text(json.dumps(probe, ensure_ascii=False, indent=2), encoding="utf-8")
        manifest_path.write_text(
            json.dumps(plan.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return RenderResult(
            rendered=True,
            output_path=str(output),
            artifacts={"ffprobe": str(probe_path), "manifest": str(manifest_path)},
            message="vertical MP4 rendered and validated with ffprobe",
        )

    def _write_text_files(self, plan: EngagementPlan, directory: Path) -> dict[str, Path]:
        values = {
            "hook": plan.hook.text,
            "question": plan.main_question + ("\n" + "  •  ".join(plan.silent_viewing.options) if plan.silent_viewing.options else ""),
            "think": plan.thinking_time.prompt_text or "أوقف الفيديو وفكّر!",
            "hint": plan.hint.text if plan.hint else "تلميح: ركّز على التفاصيل",
            "reveal": f"الإجابة: {plan.reveal.answer}",
            "explanation": plan.explanation.text,
            "extra": plan.extra_puzzle.text if plan.extra_puzzle else "",
            "comment": plan.comment_prompt.text,
            "share": plan.share_trigger.text,
        }
        paths: dict[str, Path] = {}
        for key, value in values.items():
            path = directory / f"{key}.txt"
            path.write_text(value, encoding="utf-8")
            paths[key] = path
        return paths

    def _filter_graph(self, plan: EngagementPlan, text_files: dict[str, Path]) -> str:
        filters = []
        font = self._filter_path(self.font_file)
        for scene in plan.pacing.scenes:
            key = scene.purpose.value
            if key not in text_files or not text_files[key].read_text(encoding="utf-8"):
                continue
            size = 72 if scene.purpose is ScenePurpose.HOOK else 58
            if scene.purpose is ScenePurpose.EXPLANATION:
                size = 48
            if scene.purpose in (ScenePurpose.COMMENT, ScenePurpose.SHARE):
                size = 46
            start, end = scene.start_s, scene.end_s
            filters.append(
                "drawtext="
                f"fontfile={font}:textfile={self._filter_path(text_files[key])}:"
                f"fontcolor=white:fontsize={size}:line_spacing=18:"
                "x=(w-text_w)/2:y=(h-text_h)/2:"
                f"enable='between(t\\,{start}\\,{end})'"
            )
        think = next((s for s in plan.pacing.scenes if s.purpose is ScenePurpose.THINK), None)
        if think:
            progress = f"(iw-160)*(1-(t-{think.start_s:.3f})/{think.end_s - think.start_s:.3f})"
            filters.append(
                "drawbox=x=80:y=h-210:w='" + progress + "':h=24:color=0x30d5c8:t=fill:"
                f"enable='between(t\\,{think.start_s}\\,{think.end_s})'"
            )
        filters.append(
            "drawtext="
            f"fontfile={font}:text='لغز عربي':fontcolor=0x30d5c8:fontsize=32:"
            "x=60:y=60"
        )
        return ",".join(filters) + "[vout]"

    @staticmethod
    def _filter_path(path: str | Path) -> str:
        return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")

    def _probe(self, output: Path) -> dict | None:
        if shutil.which(self.ffprobe_bin) is None:
            return None
        command = [
            self.ffprobe_bin,
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(output),
        ]
        completed = subprocess.run(command, check=False, capture_output=True, text=True)
        if completed.returncode != 0:
            return None
        try:
            probe = json.loads(completed.stdout)
        except json.JSONDecodeError:
            return None
        streams = probe.get("streams", [])
        video = next((item for item in streams if item.get("codec_type") == "video"), None)
        audio = next((item for item in streams if item.get("codec_type") == "audio"), None)
        if not video or not audio or video.get("width") != self.width or video.get("height") != self.height:
            return None
        return probe
