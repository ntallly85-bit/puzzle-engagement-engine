# محرك التفاعل والاحتفاظ والانتشار

[![CI](https://github.com/ntallly85-bit/puzzle-engagement-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/ntallly85-bit/puzzle-engagement-engine/actions/workflows/ci.yml)

**Puzzle Engagement Engine** — مستودع مستقل يبني خطة تفاعل كاملة لفيديوهات الألغاز القصيرة، ويفحصها قبل التصدير، ثم يتعلم من بيانات الأداء الحقيقية.

> هذا المحرك لا يضمن الانتشار أو المشاهدات. هو يطبّق أفضل ممارسات تصميم المحتوى القابل للتفاعل، ويقيس النتائج الفعلية لتحسين الإنتاج اللاحق.

---

## ما يفعله المحرك

يحوّل لغزاً موثّقاً إلى خطة إنتاج قابلة للتنفيذ تشمل:

- خطافاً بصرياً وصوتياً يظهر التحدي خلال أول ثانيتين.
- نسخة مفهومة بالكامل دون صوت: سؤال، خيارات، مؤقت، إجابة، شرح، وترجمة عند الحاجة.
- وقت تفكير بين 3 و5 ثوانٍ مع عداد بصري متحرك.
- كشفاً واضحاً للحل وشرحاً مختصراً.
- دعوة محددة للتعليق، ودعوة طبيعية للمشاركة بصياغة متجددة.
- لغزاً إضافياً مفتوحاً في النهاية دون كشف حله (Smart Loop).
- تفصيلة خادعة عادلة عند توفرها، مع رفض أي تفصيلة مضللة.
- إيقاعاً بصرياً متصلاً بلا فترات انتظار ميتة.
- ملف MP4 فعلياً عند الطلب، مع مسار صوتي مركّب للخطاف والنقرات ولحظة الكشف، وتحقق آلي من الدقة والترميز والمدة وقابلية فك الترميز.
- تعليقاً صوتياً عربياً عبر Edge TTS أو أي أداة محلية، مخلوطاً مع المؤثرات ومكتوباً في طبقة ترجمة.
- تدقيقاً بصرياً يقرأ إطارات حقيقية ويتحقق من عدم الفراغ والحركة والمناطق الآمنة.
- تكاملاً إنتاجياً عبر HTTP مع كل محركات Puzzle Studio، وتحققاً موقّعاً من الحل.
- نشراً حقيقياً إلى YouTube Shorts وTikTok وInstagram Reels، مع تشغيل تجريبي وجدولة دائمة.

ثم يمرر الخطة عبر **11 فحصاً**، ويحاول إصلاح المشكلات الميكانيكية، ولا يسلّم الفيديو لمحرك الفيديو إلا بعد الاجتياز. ويوفر المستودع محول FFmpeg مرجعياً ينتج MP4 حقيقياً للاختبار والتشغيل المحلي.

---

## التثبيت

يتطلب Python 3.11 أو أحدث و`uv`.

```bash
uv sync --dev
```

للتشغيل فقط مع إنتاج الفيديو:

```bash
uv sync --extra video
```

## التشغيل على Termux (هاتف أندرويد)

المشروع يعمل على Termux عبر Python النظامي وFFmpeg النظامي، دون الحاجة إلى `uv` أو `node`.

```bash
pkg update
pkg install -y git python ffmpeg
cd ~
git clone https://github.com/ntallly85-bit/puzzle-engagement-engine.git
cd puzzle-engagement-engine
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e . --no-deps
python -m pip install "pydantic>=2.7,<3" arabic-reshaper python-bidi pillow
```

إذا فشل تثبيت `pydantic` أو `pillow` بسبب البناء من المصدر:

```bash
pkg install -y python-pydantic python-pillow rust binutils
rm -rf .venv
python -m venv --system-site-packages .venv
source .venv/bin/activate
python -m pip install -e . --no-deps
python -m pip install arabic-reshaper python-bidi
```

بعد التثبيت:

```bash
engagement demo --data-dir data --out-dir out
```

ولإنتاج MP4 حقيقي باستخدام FFmpeg المثبت في Termux:

```bash
engagement demo --data-dir data --out-dir out --video \
  --visual-audit --ffmpeg "$(command -v ffmpeg)"
```

`--ffmpeg` مهم على أندرويد لأن Binary `imageio-ffmpeg` قد لا يكون متوافقاً مع Termux؛ المشروع يستخدم FFmpeg النظامي عند تمرير المسار. لا تحتاج إلى تثبيت `imageio-ffmpeg` إذا استخدمت `--ffmpeg`.

لمشاهدة الفيديو من مدير الملفات:

```bash
termux-setup-storage
cp out/*.mp4 ~/storage/downloads/
```

يمكن أيضاً تحميل المشروع كملف ZIP من GitHub:

```text
https://github.com/ntallly85-bit/puzzle-engagement-engine/archive/refs/heads/main.zip
```

ثم فك الضغط داخل Termux:

```bash
pkg install -y unzip
unzip puzzle-engagement-engine-main.zip
cd puzzle-engagement-engine-main
```

---
## تجربة كاملة في أمر واحد

```bash
uv run engagement demo --data-dir data --out-dir out --video
```

سينتج:

- `out/plan.json` — خطة التفاعل الكاملة.
- `out/gate.json` — تقرير بوابات الجودة.
- `out/production.json` — نتيجة الإنتاج.
- `out/<plan_id>.mp4` — فيديو H.264 عمودي مع صوت AAC عند استخدام `--video`.
- `out/<plan_id>.render.json` — بيان التسليم (render manifest) عند عدم استخدام `--video`.

مثال مختصر من الناتج:

```text
status: approved
gate: PASS  score=1.000
  [PASS] hook_attention: ناجح
  [PASS] silent_viewing: ناجح
  [PASS] text_legibility_safe_zone: ناجح
  ...
```

> `ManifestVideoEngine` يكتب بيان الخطة فقط. أما `FfmpegVideoEngine` فينتج MP4 حقيقياً (H.264 + AAC) دون الحاجة إلى تثبيت ffmpeg على النظام عند توفر `imageio-ffmpeg`، أو باستخدام `--ffmpeg` مع FFmpeg النظامي (مثل Termux). الملف لا يُعتمد إلا بعد فحص الأبعاد وFPS والمدة ووجود الصوت وقابلية فك الترميز.

---

## إنشاء فيديو MP4 فعلي

```bash
uv sync --extra video
uv run engagement demo --data-dir data --out-dir out --video
```

مثال من الناتج:

```text
status: approved
render: out/<plan_id>.mp4
media: 1080x1920, 30 fps, 23.150s, h264/aac
gate: PASS  score=1.000
```

خصائص الفيديو الافتراضية:

- 1080×1920، 30 إطاراً في الثانية، H.264 مع `yuv420p` و`+faststart`.
- صوت AAC أحادي: طبقة Ambient منخفضة طوال الفيديو لمنع الصمت الطويل، مع Whoosh وضربة قصيرة في الخطاف، نقرات أثناء التفكير، نغمة كشف، ولمسات عند التعليق والمشاركة.
- نص عربي مُشكّل بالاتجاه الصحيح باستخدام خط Amiri المضمّن. يستخدم `libraqm` عند توفره، ويعود إلى `arabic-reshaper` + `bidi` otherwise. الالتفاف يوازن الأسطر ويقلّص الحجم تلقائياً بدل قص النص.
- مناطق آمنة أعلى وأسفل الشاشة، وخطوط وأحجام تتكيف مع دقة الإخراج. أُزيلت خلفية «؟» الكبيرة لأنها كانت تتداخل مع النص والمؤقت.
- تحقق آلي بعد التصدير: وجود الفيديو والصوت، الدقة، FPS، المدة، H.264/AAC، وفك ترميز كامل.
- كتابة ذرية: ملف `.part.mp4` مؤقت لا يُنقل للاسم النهائي إلا بعد النجاح. عند وجود ملف سابق يُختار اسم جديد بدل الكتابة فوقه.

لإنتاج فيديو صامت أو استخدام صوت خارجي:

```python
from engagement_engine.video import FfmpegVideoEngine

renderer = FfmpegVideoEngine("out", width=1080, height=1920, fps=30, include_audio=False)
result = renderer.render(plan)
print(result.output_path)

with_voice = FfmpegVideoEngine("out", audio_path="voice.wav", overwrite=True)
```

المحول المرجعي ينتج صوتاً مركّباً، وليس تعليقاً صوتياً بشرياً. يمكن استبداله بمحرك الفيديو الإنتاجي في Puzzle Studio مع الحفاظ على عقد `EngagementPlan`.

التفاصيل الكاملة، وحالات الفشل، وما تم اختباره وما لم يُختبر، في [docs/video-rendering.md](docs/video-rendering.md).

## تكامل الإنتاج

- [docs/production-integrations.md](docs/production-integrations.md): عقد HTTP مع كل محركات Puzzle Studio، والتحقق الموقّع.
- [docs/publishing.md](docs/publishing.md): النشر إلى YouTube/TikTok/Instagram والجدولة.
- [docs/voiceover.md](docs/voiceover.md): التعليق الصوتي العربي والدمج.
- [docs/visual-qa.md](docs/visual-qa.md): تدقيق الإطارات والمناطق الآمنة.

---

## خط الإنتاج

```text
Puzzle Brief موثّق
        │
        ▼
Engagement Planner ──► خطة تفاعل كاملة
        │
        ▼
Channel Consistency Engine ──► فحص الهوية
        │
        ▼
Engagement Quality Gate ──► 11 فحصاً
        │            │
        │            ├── فشل قابل للإصلاح ──► Auto Repair ──► إعادة الفحص
        │            └── فشل غير قابل للإصلاح ──► BLOCKED
        ▼
Video Engine ──► Manifest أو MP4 (FFmpeg) + تعليق صوتي
        │
        ▼
Media Validation ──► دقة/FPS/مدة/صوت/فك ترميز
        │
        ▼
Visual QA ──► إطارات حقيقية ومناطق آمنة
        │
        ▼
Metadata Engine ──► عنوان ووصف وهاشتاغات
        │
        ▼
Publishing / Scheduler ──► YouTube / TikTok / Instagram
        │
        ▼
Channel Memory ──► تسجيل الخطة وتدوير الصياغات
```

التفاصيل في [docs/architecture.md](docs/architecture.md).

---

## بوابات الجودة

| # | الفحص | المعرّف | يحجب؟ |
|---|---|---|---|
| 1 | الخطاف خلال أول ثانيتين | `hook_attention` | نعم |
| 2 | الفهم دون صوت | `silent_viewing` | نعم |
| 3 | وضوح النص والمنطقة الآمنة | `text_legibility_safe_zone` | نعم |
| 4 | وقت التفكير | `thinking_time` | نعم |
| 5 | إيقاع الفيديو | `pacing` | نعم |
| 6 | صحة الحل ووضوحه | `solution_correctness` | نعم |
| 7 | فرصة التعليق | `comment_opportunity` | نعم |
| 8 | دعوة المشاركة | `share_invitation` | نعم |
| 9 | الحلقة الذكية | `smart_loop` | عند وجود لغز إضافي |
| 10 | عدالة التفصيلة الخادعة | `debate_fairness` | عند وجود تفصيلة |
| 11 | اتساق هوية القناة | `channel_consistency` | نعم |

كل فحص يعيد `pass` أو `warn` أو `fail` مع سبب واضح وخطوة إصلاح مقترحة. التفاصيل والحدود في [docs/quality-gates.md](docs/quality-gates.md).

---

## التكامل مع محركات Puzzle Studio

المحرك لا يعمل بمعزل. يعرّف عقوداً واضحة في `engagement_engine.integrations.protocols`:

| المحرك | العقد | الدور |
|---|---|---|
| Hook Intelligence Engine | `propose_hooks` | اقتراح خطافات قصيرة |
| Story Engine | `beats` | إضافة إيقاعات سردية إلى الخطة |
| Puzzle Intelligence Engine | `get_puzzle` / `verify_solution` | جلب اللغز والتحقق من الحل |
| Video Engine | `render` | استهلاك الخطة وإنتاج الفيديو |
| Emoji & Motion Graphics Engine | `motion_cues` | إضافة إشارات حركة |
| Channel Consistency Engine | `check` | فحص الهوية والنبرة |
| Metadata Engine | `build` | العنوان والوصف والهاشتاغات |
| Quality Assurance | `audit` | تدقيق إضافي اختياري |
| Channel Memory | `record_plan` / `recent_*` | تدوير الصياغات وحفظ التاريخ |
| Analytics Engine | `fetch_records` | جلب بيانات الأداء الحقيقية |

مثال ربط:

```python
from engagement_engine import EngagementEngine, PlannerOptions

engine = EngagementEngine(
    puzzle_engine=my_puzzle_engine,
    video_engine=my_video_engine,
    hook_engine=my_hook_engine,
    consistency_engine=my_consistency_engine,
    metadata_engine=my_metadata_engine,
    memory=my_channel_memory,
    learning=my_learning,
    analytics=my_analytics,
)

result = engine.produce("puzzle-123", PlannerOptions(include_extra_puzzle=True))
if result.status.value == "approved":
    print(result.render.output_path)
else:
    print(result.gate.blocking_failures)
```

التفاصيل في [docs/integration.md](docs/integration.md).

---

## التعلم من الأداء

يسجل المحرك بيانات حقيقية فقط. لا يختلق أرقاماً ولا يستنتج نجاحاً من بيانات غائبة.

```bash
uv run engagement learn add --record examples/sample_performance.json --data-dir data
uv run engagement learn report --channel demo-channel --data-dir data
uv run engagement learn suggest --channel demo-channel --data-dir data
uv run engagement learn commit --channel demo-channel \
  --suggestion-ids "hook_style_odd_hint_retention_rate" \
  --note "اعتماد الخطاف الفائز" --data-dir data
```

القواعد:

- القيم الناقصة تُستبعد من العينة ولا تُعوَّض.
- الاقتراح لا يظهر إلا إذا تجاوزت العينة الحد الأدنى.
- الاقتراح يذكر العينة والفرق والمقارنة.
- هوية القناة مقفلة، وأي اقتراح يمسها يُرفض.
- كل تغيير استراتيجي يُحفظ كإصدار جديد، ولا يُستبدل التاريخ.

التفاصيل في [docs/performance-learning.md](docs/performance-learning.md).

---

## واجهة الأوامر

```text
engagement plan   --brief BRIEF.json --out PLAN.json [--data-dir DIR]
engagement check  --plan PLAN.json [--out REPORT.json]
engagement repair --plan PLAN.json --out REPAIRED.json [--report-out REPORT.json]
engagement demo     [--data-dir DIR] [--out-dir DIR] [--video]
                   [--platform shorts|tiktok|reels] [--visual-audit]
                   [--edge-tts | --tts-command CMD]
engagement audit    --video FILE --plan PLAN.json [--out REPORT.json]
engagement voice    --plan PLAN.json --out VOICE.wav [--edge-tts | --tts-command CMD]
engagement remote   --studio-url URL --puzzle-id ID --out RESULT.json
engagement publish  --platform youtube|tiktok|instagram --video FILE --title TITLE [--dry-run]
engagement schedule add|list|run|cancel ...
engagement learn    add|report|suggest|commit|sync ...
```

استخدم `--config CONFIG.json` قبل الأمر لتغيير الحدود الافتراضية.

---

## بنية المستودع

```text
src/engagement_engine/
  config.py            حدود كل بوابة
  models.py            نماذج المجال والتحقق
  text.py              أدوات النص العربي والتباين
  copy_library.py      صياغات الخطاف والمشاركة والتعليق
  planner.py           Engagement Planner
  gates.py             بوابات الجودة الـ11
  repair.py            الإصلاح الميكانيكي وإعادة الفحص
  learning.py          التعلم من الأداء وإصدارات الاستراتيجية
  memory.py            ذاكرة القناة
  storage.py           تخزين JSON ذري
  engine.py            التنسيق الكامل
  cli.py               واجهة الأوامر
  video.py             واجهة الاستيراد العامة لمحرك الفيديو
  verification.py      تحقق بنيوي وسجل توقيع HMAC
  analytics.py         محولات YouTube/TikTok/Instagram وCSV
  publishing.py        نشر حقيقي، إيصالات، وجدولة دائمة
  voice.py             Edge TTS/أمر محلي، توقيت، ودمج صوتي
  visual.py            تدقيق إطارات حقيقية ومناطق آمنة
  integrations/        عقود ومراجع محركات Puzzle Studio
    http.py            عميل HTTP مع مهلة وإعادة محاولة محدودة
    puzzle_studio.py   محولات HTTP الإنتاجية لكل المحركات
    ffmpeg.py          محول إنتاج MP4 مع الصوت والنص العربي والتحقق من الوسائط
  assets/              خط Amiri العربي المضمّن وترخيصه
tests/                 أكثر من 200 اختبار
docs/                  المعمارية والبوابات والتكامل والتعلم وإنتاج الفيديو ومصفوفة التتبع
examples/              لغز وبيانات أداء تجريبية
```

---

## الاختبارات

```bash
uv run pytest
uv run pytest --cov=engagement_engine --cov-report=term-missing --cov-fail-under=90
uv run pytest tests/test_video_acceptance.py -q
```

الاختبارات تغطي النص العربي، البوابات الإحدى عشرة، المخطط، الإصلاح، الذاكرة، التعلم، التكامل، واجهة الأوامر، وإنتاج MP4 فعلي مع مسار صوتي AAC، والتحقق الموقّع، ومحولات المنصات عبر خادم HTTP محلي حقيقي، والتعليق الصوتي، والتدقيق البصري، والنشر والجدولة. اختبار القبول ينتج فيديو 1080×1920 بـ30 fps، ويفحص الدقة وFPS والمدة وH.264/AAC وفك الترميز وعدم وجود صمت طويل. اختبارات الفشل تغطي غياب FFmpeg، فشل الأمر، المهلة، الصوت المفقود/التالف، MP4 التالف، الدقة الخاطئة، الصلاحيات، الأسماء العربية، النص الطويل، والمشاهد غير الكافية.

الحد الأدنى للتغطية 90% مفروض في `pyproject.toml` وCI. راجع [docs/traceability.md](docs/traceability.md) لمصفوفة ربط المتطلبات بالكود والاختبارات.

---

## مبادئ غير قابلة للتفاوض

1. لا يُعتمد فيديو إذا لم يظهر التحدي بوضوح خلال أول ثانيتين.
2. لا يُعتمد فيديو غير مفهوم دون صوت.
3. لا يُعرض حل غير موثّق.
4. لا تُستخدم تفصيلة خادعة غير عادلة.
5. لا تُختلق أرقام أداء.
6. لا تتغير هوية القناة تلقائياً.
7. الإصلاح لا يخفي فشلاً؛ إذا تعذّر الإصلاح يبقى الفيديو محجوباً.
