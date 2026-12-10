# Android / Termux guide

ثبت Python 3.11 أو أحدث وFFmpeg عبر مدير حزم Termux، ثم ثبّت المشروع باستخدام `uv` أو البيئة الافتراضية المتاحة. لا يحتاج renderer إلى GPU أو خدمة خارجية.

شغّل:

```bash
ffmpeg -version
ffprobe -version
uv sync --dev
uv run engagement demo --data-dir data --out-dir out
```

لخفض الذاكرة مرّر مجلد إخراج محليًا، وشغّل إنتاجًا واحدًا في كل مرة. يمكن استئناف العمل بإعادة تشغيل الأمر؛ الملفات المؤقتة تنظف تلقائيًا، بينما يبقى MP4 وملف ffprobe بعد نجاح التصدير.
