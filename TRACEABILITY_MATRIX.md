# Traceability matrix

| المتطلب | التنفيذ | الاختبار | الحالة |
|---|---|---|---|
| التحقق قبل التخطيط | `engine.py`, `protocols.py` | `test_engine.py::test_engine_rejects_unverified_puzzle` | منفذ ومختبر |
| hook خلال ثانيتين | `planner.py`, `gates.py`, `config.py` | `test_gates.py` | منفذ ومختبر |
| الفهم دون صوت | `models.py`, `gates.py` | `test_gates.py` | منفذ ومختبر |
| إصلاح ميكانيكي محدود | `repair.py` | `test_repair.py`, `test_engine.py` | منفذ ومختبر |
| هوية قناة ثابتة | `memory.py`, `defaults.py`, `gates.py` | `test_engine.py` | منفذ ومختبر |
| MP4 عمودي 9:16 | `video.py` | `tests/test_video.py` | منفذ ومختبر |
| نص عربي وخط | `video.py` | `tests/test_video.py` + ffprobe | منفذ ومختبر |
| صوت داخل الملف | `video.py` | `tests/test_video.py` | منفذ ومختبر |
| التحقق النهائي | `video.py::_probe` | `tests/test_video.py` | منفذ ومختبر |
| TTS عربي حقيقي | غير موجود | لا يوجد | ناقص |
| أصول وصور قابلة لإعادة الاستخدام | غير موجود | لا يوجد | ناقص |
| أنواع الألغاز التسعة بعقود مستقلة | `PuzzleBrief` فقط | اختبارات عامة | جزئي |
| تعلم من Analytics | `learning.py`, `defaults.py` | `test_learning.py` | منفذ ومختبر |
| تشغيل Windows وTermux | guides + حقن المسارات | لم يُشغّل على الجهازين | غير متحقق |
