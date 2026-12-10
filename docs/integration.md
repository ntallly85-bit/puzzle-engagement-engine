# التكامل مع محركات Puzzle Studio

هذه الوحدة ليست إضافة شكلية. كل محرك في Puzzle Studio له عقد واضح، والوحدة تستهلكه أو تسلّم له مخرجات قابلة للتنفيذ.

## خريطة التكامل

| المحرك | العقد | متى يُستدعى | ماذا يحدث عند الفشل |
|---|---|---|---|
| Puzzle Intelligence Engine | `get_puzzle`, `verify_solution` | قبل التخطيط | `UnverifiedPuzzleError` |
| Hook Intelligence Engine | `propose_hooks` | داخل المخطط | يعود لخطافات القوالب |
| Story Engine | `beats` | بعد التخطيط | تُترك `metadata.story_beats` فارغة |
| Emoji & Motion Graphics Engine | `motion_cues` | بعد التخطيط | تُترك `metadata.motion_cues` فارغة |
| Channel Consistency Engine | `check` | قبل البوابة | فشل حاجب `channel_consistency` |
| Video Engine | `render` | بعد اجتياز البوابة | `blocked` مع سبب |
| Metadata Engine | `build` | بعد نجاح العرض | تُستخدم بيانات وصفية افتراضية |
| Quality Assurance | `audit` | اختياري | يمكن دمجه كفحص إضافي |
| Channel Memory | `record_plan`, `recent_*` | قبل وبعد الإنتاج | لا دوران للصياغات |
| Analytics Engine | `fetch_records` | عند مزامنة التعلم | لا بيانات جديدة |

## العقود

```python
from engagement_engine.integrations.protocols import (
    PuzzleIntelligenceEngine,
    HookIntelligenceEngine,
    StoryEngine,
    EmojiMotionEngine,
    VideoEngine,
    ChannelConsistencyEngine,
    MetadataEngine,
    AnalyticsEngine,
)
```

### Puzzle Intelligence Engine

```python
def get_puzzle(self, puzzle_id: str) -> PuzzleBrief: ...
def verify_solution(self, puzzle: PuzzleBrief) -> SolutionVerification: ...
```

`verify_solution` يجب أن يعيد `verified=True` وإلا يتوقف الإنتاج. إذا أعاد إجابات موثقة إضافية، تُضاف إلى `accepted_answers` قبل التخطيط.

### Hook Intelligence Engine

```python
def propose_hooks(self, puzzle: PuzzleBrief, limit: int = 5) -> list[HookProposal]: ...
```

المخطط يرفض أي اقتراح:

- يبدأ بتحية.
- يتجاوز حد الكلمات.
- يحتوي حركة أو مؤثراً غير معروف.

ثم ينتقل للاقتراح التالي، وإن فشل الجميع يعود لخطافات القوالب.

### Story Engine و Emoji & Motion Graphics Engine

```python
def beats(self, puzzle: PuzzleBrief) -> list[str]: ...
def motion_cues(self, puzzle: PuzzleBrief) -> list[str]: ...
```

النتائج تُضاف إلى `plan.metadata["story_beats"]` و`plan.metadata["motion_cues"]` ولا تؤثر على البوابات. هذا يسمح لمحرك الفيديو باستخدامها دون تغيير عقد الخطة.

### Video Engine

```python
def render(self, plan: EngagementPlan) -> RenderResult: ...
```

لا يُستدعى إلا بعد `gate.passed == true`. إذا أعاد `rendered=False` تصبح النتيجة `blocked` ولا تُسجل الخطة في الذاكرة.

التنفيذ المرجعي `FfmpegVideoEngine` ينتج MP4 حقيقياً:

```python
from engagement_engine.video import FfmpegVideoEngine

video_engine = FfmpegVideoEngine(
    "out/renders",
    width=1080,
    height=1920,
    fps=30,
    include_audio=True,
    overwrite=False,
)
```

- `include_audio=True` يضيف طبقة Ambient ونقرات ونغمة كشف بصيغة AAC؛ لا توجد فترة صمت طويلة.
- `audio_path` يتيح تمرير تعليق صوتي أو موسيقى خارجية بعد التحقق من الملف.
- `include_audio=False` ينتج فيديو صامتاً.
- `overwrite=False` (الافتراضي) يختار اسماً جديداً بدل الكتابة فوق ملف سابق؛ `overwrite=True` يستبدل ذرياً.
- `ffmpeg_exe` و`render_timeout_s` مفيدان للاختبار والبيئات المقيدة.
- لا يحتاج ffmpeg على النظام؛ `imageio-ffmpeg` يوفر Binary ثابتاً.
- الملف الناتج يمر عبر `validate_media`: أبعاد، FPS، مدة، H.264/AAC، وفك ترميز كامل. أي فشل يعيد `rendered=False` ويحذف الملف المؤقت.
- يمكن استبداله بأي محرك يلتزم بعقد `render(plan) -> RenderResult`.

### Channel Consistency Engine

```python
def check(self, plan: EngagementPlan) -> ConsistencyReport: ...
```

أي مشكلة `blocking=true` تمنع الإنتاج. الوحدة لا تحاول تعديل الهوية.

### Metadata Engine

```python
def build(self, plan: EngagementPlan) -> VideoMetadata: ...
```

العنوان والوصف والهاشتاغات لا تكشف الحل.

### Channel Memory

```python
def recent_share_phrases(self, channel_id: str, limit: int = 8) -> list[str]: ...
def recent_comment_phrases(self, channel_id: str, limit: int = 8) -> list[str]: ...
def recent_hook_texts(self, channel_id: str, limit: int = 8) -> list[str]: ...
def record_plan(self, plan: EngagementPlan) -> None: ...
```

الترتيب: الأحدث أولاً. المخطط يستخدمه لاختيار صياغة غير مستخدمة مؤخراً.

### Analytics Engine

```python
def fetch_records(self, channel_id: str, since: datetime | None = None) -> list[PerformanceRecord]: ...
```

السجلات تُضاف إلى مخزن التعلم مع إزالة التكرار حسب `video_id`.

## تسلسل التنفيذ

```python
result = engine.produce(
    "puzzle-123",
    PlannerOptions(
        include_extra_puzzle=True,
        include_debate=True,
        voiceover=True,
    ),
)
```

1. `get_puzzle`
2. `verify_solution`
3. `planner.plan`
4. إضافة `story_beats` و`motion_cues`
5. `consistency_engine.check`
6. `gate.evaluate`
7. إصلاح وإعادة فحص حتى `max_repair_attempts`
8. `video_engine.render`
9. `metadata_engine.build`
10. `memory.record_plan`

## مثال تنفيذ محلي كامل

```python
from engagement_engine import EngagementEngine, PerformanceLearning
from engagement_engine.integrations.defaults import (
    BasicConsistencyEngine,
    DefaultMetadataEngine,
    JsonAnalyticsEngine,
    ManifestVideoEngine,
    StaticPuzzleCatalog,
    TemplateHookIntelligence,
)
from engagement_engine.memory import LocalChannelMemory

engine = EngagementEngine(
    puzzle_engine=StaticPuzzleCatalog([my_puzzle]),
    video_engine=ManifestVideoEngine("out/renders"),
    hook_engine=TemplateHookIntelligence(),
    consistency_engine=BasicConsistencyEngine(identity=my_channel_identity),
    metadata_engine=DefaultMetadataEngine(),
    memory=LocalChannelMemory("data"),
    learning=PerformanceLearning("data"),
    analytics=JsonAnalyticsEngine("data"),
)
```

لإنتاج MP4 بدلاً من بيان JSON، استبدل `ManifestVideoEngine` بـ:

```python
from engagement_engine.video import FfmpegVideoEngine

video_engine = FfmpegVideoEngine("out/renders")
```

المحرك يتحقق من MP4 الناتج تلقائياً قبل اعتماده. للتحقق اليدوي:

```python
from engagement_engine.video import validate_media

info = validate_media("out/renders/plan.mp4", expected_width=1080, expected_height=1920)
```

## التكامل الإلزامي — أين يظهر في الكود

| المتطلب | المكان |
|---|---|
| Hook Intelligence | `EngagementPlanner._hook` |
| Story Engine | `EngagementEngine.produce` → `metadata.story_beats` |
| Puzzle Intelligence | `EngagementEngine.produce` قبل التخطيط |
| Video Engine | `EngagementEngine.produce` بعد البوابة |
| Emoji & Motion | `EngagementEngine.produce` → `metadata.motion_cues` |
| Channel Consistency | `EngagementEngine._consistency` + الفحص 11 |
| Metadata | `EngagementEngine.produce` |
| Quality Assurance | `EngagementQualityGate` + عقد `QualityAssurance` |
| Channel Memory | `EngagementPlanner` + `EngagementEngine` |
| Analytics | `PerformanceLearning.sync_from_analytics` |

## التعامل مع الأخطاء

- `UnverifiedPuzzleError`: اللغز غير موثّق.
- `EngagementEngineError`: لغز غير موجود أو JSON غير صالح.
- `InvalidPerformanceRecordError`: سجل أداء غير صالح.
- `StrategyIdentityViolationError`: اقتراح يمس هوية القناة.
- `StorageError`: فشل قراءة أو كتابة التخزين.

كل هذه الأخطاء ترث من `EngagementEngineError` وتُعرض في CLI برمز خروج `2`.
