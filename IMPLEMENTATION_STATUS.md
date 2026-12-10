# Implementation status

| المجال | الحالة | الدليل |
|---|---|---|
| التخطيط وبناء الخطة | IMPLEMENTED_AND_TESTED | `planner.py`, اختبارات planner وengine |
| بوابات الجودة الـ11 | IMPLEMENTED_AND_TESTED | `gates.py`, `tests/test_gates.py` |
| الإصلاح الميكانيكي | IMPLEMENTED_AND_TESTED | `repair.py`, `tests/test_repair.py` |
| ذاكرة القناة والتعلم | IMPLEMENTED_AND_TESTED | `memory.py`, `learning.py`, الاختبارات |
| عقود Puzzle Studio | CONTRACT_ONLY | `integrations/protocols.py` |
| Manifest renderer | IMPLEMENTED_AND_TESTED | `ManifestVideoEngine`، JSON فقط |
| MP4 renderer | IMPLEMENTED_AND_TESTED | `video.py`, `tests/test_video.py` |
| النص العربي والخط العمودي | IMPLEMENTED_AND_TESTED | FFmpeg drawtext وffprobe |
| TTS عربي قابل للتبديل | PARTIALLY_IMPLEMENTED | `PlannerOptions.voiceover` وحقن VideoEngine؛ لا adapter TTS محلي |
| الأصول والصور والقصاصات | MISSING | لا يوجد asset catalog فعلي |
| أنواع الألغاز التسعة بعقود مستقلة | PARTIALLY_IMPLEMENTED | `PuzzleBrief.puzzle_type` بلا registry تحقق لكل نوع |
| Analytics واقتراح الاستراتيجية | IMPLEMENTED_AND_TESTED | `learning.py` واختبارات السجلات الحقيقية |
| Android/Termux وWindows | IMPLEMENTED_BUT_UNVERIFIED | تعليمات ومسارات قابلة للحقن؛ لم تُشغّل على الجهازين |
| GitHub CI media validation | PARTIALLY_IMPLEMENTED | اختبارات media محلية؛ يلزم تثبيت FFmpeg في CI |
