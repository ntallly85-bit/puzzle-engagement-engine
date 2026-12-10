# مصفوفة التتبع — من المتطلب إلى الكود والاختبار

هذه المصفوفة تربط أقسام وحدة الانتشار والاحتفاظ والتفاعل بالتنفيذ والاختبارات. كل صف يشير إلى مصدر الحقيقة في الكود، والفحص الذي يثبت السلوك.

| # | المتطلب | التنفيذ | الاختبار |
|---|---|---|---|
| 1 | Hook خلال أول ثانيتين | `planner._hook`، `gates._hook`، `ffmpeg._draw_header` ومشهد `hook` | `test_planner.py`, `test_gates.py`, `test_video_acceptance.py::test_end_to_end_arabic_puzzle_video` |
| 2 | الفهم دون صوت | `models.SilentViewingSpec`، `planner` يملأ `on_screen_elements`، `gates._silent_viewing` | `test_gates.py`, `test_planner.py`, `test_video_acceptance.py` |
| 3 | وقت تفكير 3–5 ثوانٍ | `models.ThinkingTime`، `planner`، `gates._thinking_time`، `ffmpeg._draw_timer` | `test_planner.py`, `test_gates.py`, `test_video_failures.py` |
| 4 | Smart Loop بلا كشف الحل | `models.ExtraPuzzle`، `planner`، `gates._loop`، مشهد `extra_puzzle` | `test_gates.py`, `test_planner.py`, `test_video_acceptance.py` |
| 5 | Debate Trigger عادل | `models.DebateTrigger`، `planner`، `gates._debate` | `test_gates.py`, `test_planner.py`, `test_repair.py` |
| 6 | دعوة تعليق محددة | `copy_library.CommentLibrary`، `planner`، `gates._comment` | `test_planner.py`, `test_gates.py` |
| 7 | دعوة مشاركة طبيعية | `copy_library.ShareTriggerLibrary`، `planner`، `gates._share` | `test_planner.py`, `test_gates.py` |
| 8 | إيقاع بلا انتظار ممل | `planner` يبني `PacingPlan`، `gates._pacing`، انتقالات الرسم | `test_planner.py`, `test_gates.py`, `test_video_failures.py::test_overlapping_timeline_is_rejected` |
| 9 | Engagement Planner | `planner.EngagementPlanner.plan`، `models.EngagementPlan` | `test_planner.py`, `test_engine.py`, `test_cli.py` |
| 10 | Engagement Quality Gate | `gates.EngagementQualityGate`، `models.QualityGateReport` | `test_gates.py`, `test_engine.py` |
| 11 | التعلم من الأداء | `learning.PerformanceLearning`، `models.PerformanceRecord` | `test_learning.py`, `test_engine.py`, `test_cli.py` |
| 12 | ذاكرة القناة | `memory.LocalChannelMemory`، `InMemoryChannelMemory`، `NullChannelMemory` | `test_memory.py`, `test_engine.py` |
| 13 | التكامل مع محركات Puzzle Studio | `integrations/protocols.py`، `integrations/defaults.py`، `engine.EngagementEngine` | `test_engine.py`, `test_planner.py` |
| 14 | إنتاج MP4 حقيقي | `integrations/ffmpeg.py`، `video.py` | `test_video_renderer.py`, `test_video_acceptance.py` |
| 15 | تحقق الوسائط والفشل الآمن | `probe_media`، `validate_media`، `_validate_plan`، `_run_ffmpeg` | `test_video_failures.py`, `test_video_acceptance.py` |
| 16 | واجهة الأوامر | `cli.py` (`plan`, `check`, `repair`, `demo`, `learn`) | `test_cli.py` |
| 17 | التغطية والجودة في CI | `.github/workflows/ci.yml`، `pyproject.toml` | `uv run pytest --cov-fail-under=90`, Ruff |
| 18 | تكامل HTTP الإنتاجي | `integrations/http.py`، `integrations/puzzle_studio.py`، `build_remote_engine` | `test_http.py`, `test_puzzle_studio.py` |
| 19 | تحقق الحل وسجل التوقيع | `verification.py`، `StaticPuzzleCatalog` | `test_verification.py`, `test_engine.py` |
| 20 | تحليلات المنصات | `analytics.py` (YouTube/TikTok/Instagram/CSV) | `test_analytics.py`, `test_learning.py` |
| 21 | نشر وجدولة | `publishing.py`، `PostScheduler` | `test_publishing.py`, `test_cli_extensions.py` |
| 22 | تعليق صوتي وترجمة | `voice.py`، `VoiceoverVideoEngine` | `test_voice.py` |
| 23 | تدقيق بصري | `visual.py`، `VisualAuditor` | `test_visual.py`, `test_cli_extensions.py` |
| 24 | ملفات المنصات الآمنة والحركة | `integrations/ffmpeg.py` (`PLATFORM_SAFE_MARGINS`, `motion_graphics`) | `test_visual.py`, `test_video_acceptance.py` |

## تفاصيل إضافية

### Hook
- `starts_at_ms` يجب أن يكون 0، و`challenge_visible_by_ms <= 2000`.
- النص ممنوع أن يبدأ بتحية أو مقدمة من `banned_openings`.
- المشهد الأول يرسم النص فوراً مع تدرج خلفية وانتقال قصير.

### Silent Viewing
- `on_screen_elements` تشمل `hook`, `question`, `timer`, `answer`, `explanation`, `cta`.
- الترجمة مطلوبة عند وجود `voiceover`.
- الرسم يعرض السؤال والخيارات والعدّاد والإجابة والشرح نصياً.

### Thinking Time
- الافتراضي 3–5 ثوانٍ، ويُختار حسب الصعوبة.
- العدّاد حلقة متحركة ورقم عربي، لا يعتمد على الصوت.
- الألغاز الصعبة تضيف عبارة «أوقف الفيديو وفكر قليلاً» عند الحاجة.

### Smart Loop
- اللغز الإضافي يظهر في الثواني الأخيرة.
- `solution_revealed=false` و`asks_for_comment=true`.
- الحل غير معروض، والدعوة تطلب الإجابة في التعليقات.
- لا يُخفي حل اللغز الرئيسي.

### Debate
- `fair`, `solvable`, `answer_verified` يجب أن تكون `true`.
- `misleading` و`intentional_wrong_solution` مرفوضان.
- الإجابات المتعددة تحتاج توثيقاً صريحاً.

### Performance Learning
- لا يخترع أرقاماً؛ `InvalidPerformanceRecordError` يرفض البيانات الناقصة أو غير المتسقة.
- العتبة الافتراضية 3 سجلات قبل الاقتراحات.
- لا يغيّر هوية القناة تلقائياً؛ `StrategyIdentityViolationError` يحمي الهوية.

### التكامل الإنتاجي
- كل استدعاء HTTP يمر عبر عميل واحد بمهلة، حد لحجم الاستجابة، وإعادة محاولة محدودة.
- `SolutionVerification` لا يُقبل إلا إذا كان `verified=true`؛ السجل يوقّع البصمة بـHMAC ويتحقق من العبث.
- أسرار المنصات تُقرأ من متغيرات البيئة، وتُحجب من رسائل أخطاء HTTP.

### النشر
- YouTube يستخدم رفعاً قابلاً للاستئناف، TikTok يستطلع حالة النشر، وInstagram يتطلب رابط HTTPS عاماً.
- التشغيل التجريبي يتحقق من MP4 دون أي اتصال شبكي.
- الجدولة تحفظ الحالة وتمنع النشر المزدوج بمفتاح تكرار.

### الصوت والصورة
- `build_voiceover_script` لا يكشف حل اللغز الإضافي.
- `VoiceoverRenderer` يوحّد WAV إلى 44.1kHz ويمنع التجاوز.
- `VisualAuditor` يقرأ إطارات حقيقية ويقيس الفراغ والحركة والمناطق الآمنة.
- ملفات `shorts` و`tiktok` و`reels` تغيّر هوامش الرسم والتدقيق معاً.

### Media Validation
- `probe_media` يقرأ البيانات دون تعديل.
- `validate_media` يتحقق من التوقعات ويفك الترميز كاملاً.
- `_validate_plan` يرفض الخطط غير القابلة للرسم قبل تشغيل FFmpeg.
- الملف المؤقت `.part.mp4` لا يُعتمد إلا بعد النجاح.

## ما لا تغطيه المصفوفة

- الأداء الحقيقي على منصات الفيديو (الاحتفاظ، إعادة المشاهدة) يحتاج بيانات Analytics فعلية.
- جودة التعليق الصوتي البشري أو الموسيقى المرخّصة.
- جودة الحركة مقارنة بمحرك فيديو إنتاجي متخصص.

هذه العناصر موثقة كحدود في [video-rendering.md](video-rendering.md)، و[performance-learning.md](performance-learning.md)، و[production-integrations.md](production-integrations.md)، و[publishing.md](publishing.md)، و[voiceover.md](voiceover.md)، و[visual-qa.md](visual-qa.md).
