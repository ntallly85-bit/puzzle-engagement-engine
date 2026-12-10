# Testing strategy

تشغل الوحدة اختبارات النماذج والنصوص والمخطط والبوابات والإصلاح والتعلم وCLI. تفصل اختبارات MP4 في `tests/test_video.py`، وتتخطاها فقط عندما لا يوجد FFmpeg أو ffprobe.

اختبار media ينتج MP4 فعليًا من `SAMPLE_PUZZLE`، ثم يقرأ ملف ffprobe ويتحقق من وجود الفيديو والصوت، 1080×1920، و30 FPS، ومدة غير صفرية. نجاح JSON أو manifest وحده لا يمرر هذا الاختبار.

الأوامر:

```bash
uv run ruff check src tests
uv run pytest
uv run pytest --cov=engagement_engine --cov-report=term-missing
uv run engagement demo --data-dir data --out-dir out
```

تحتاج CI إلى تثبيت FFmpeg قبل تشغيل طبقة media validation إذا أريد إلزامها بدل skip.
