# Windows guide

ثبّت Python 3.11 أو أحدث وFFmpeg وأضف مجلدي `ffmpeg` و`ffprobe` إلى PATH. بعد ذلك:

```powershell
uv sync --dev
uv run engagement demo --data-dir data --out-dir out
uv run pytest
```

عند استخدام مسارات غير موجودة في PATH أنشئ `FFmpegVideoEngine` ومرّر `ffmpeg_bin` و`ffprobe_bin` و`font_file`. لا تحفظ هذه المسارات أو الأسرار داخل المستودع.
