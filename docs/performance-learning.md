# التعلم من الأداء

## المبدأ

لا يخترع النظام أرقاماً. كل قيمة تأتي من `PerformanceRecord` حقيقي مصدره محرك التحليلات. إذا غابت قيمة، تُستبعد من العينة ولا تُعوَّض بصفر أو متوسط.

## سجل الأداء

```python
PerformanceRecord(
    video_id="v-001",
    channel_id="demo-channel",
    plan_id="plan-123",
    puzzle_type="odd_one_out",
    hook_style="odd_hint",
    thinking_time_s=3.5,
    ending_type="smart_loop",
    views=12000,
    retention_rate=0.72,
    avg_watch_time_s=16.5,
    completion_rate=0.61,
    hook_retention_3s=0.88,
    replays=340,
    rewatch_rate=0.11,
    comments=210,
    shares=95,
    likes=1450,
    source="youtube-analytics",
    measured_at="2026-01-01T00:00:00Z",
)
```

| الحقل | إلزامي | المعنى |
|---|---|---|
| `video_id` | نعم | مفتاح إزالة التكرار |
| `channel_id` | نعم | القناة |
| `puzzle_type` | نعم | بُعد تحليل |
| `hook_style` | نعم | بُعد تحليل |
| `thinking_time_s` | نعم | بُعد تحليل |
| `ending_type` | نعم | `solution_only` / `smart_loop` / `open_loop` |
| `views` | نعم | يجب أن يكون أكبر من صفر |
| `retention_rate` | اختياري | نسبة 0..1 |
| `avg_watch_time_s` | اختياري | متوسط الثواني |
| `completion_rate` | اختياري | نسبة 0..1 |
| `hook_retention_3s` | اختياري | أداء الخطاف |
| `replays` | اختياري | مرات إعادة المشاهدة |
| `rewatch_rate` | اختياري | نسبة إعادة المشاهدة |
| `comments` / `shares` / `likes` | اختياري | تفاعل |
| `source` | نعم | مصدر البيانات |
| `measured_at` | نعم | يُحوَّل إلى UTC |

## المقاييس المحسوبة

| المقياس | المعادلة | شرط الحساب |
|---|---|---|
| `retention_rate` | متوسط القيم المتاحة | وجود قيمة |
| `avg_watch_time_s` | متوسط القيم المتاحة | وجود قيمة |
| `completion_rate` | متوسط القيم المتاحة | وجود قيمة |
| `hook_retention_3s` | متوسط القيم المتاحة | وجود قيمة |
| `rewatch_rate` | متوسط القيم المتاحة | وجود قيمة |
| `engagement_rate` | `(likes + comments + shares) / views` | وجود الثلاثة |
| `comment_share_rate` | `(comments + shares) / views` | وجود الاثنين |
| `comments` / `shares` / `replays` / `likes` | مجموع | وجود قيمة |

كل `MetricSummary` يحتوي:

- `value`: القيمة أو `None`.
- `sample_size`: عدد السجلات التي تحتوي القيمة.
- `coverage`: `sample_size / total_records`.

## الأبعاد

يُحلَّل الأداء عبر:

- `puzzle_type`
- `hook_style`
- `thinking_time` (نطاقات نصف ثانية)
- `ending_type`

كل بُعد يعيد `DimensionAnalysis` مع `sample_size` و`sufficient`. إذا كانت العينة أقل من `learning_min_sample` (3)، تُعرض القيم لكن لا تُستخدم في الاقتراحات.

## الاقتراحات

شرط إنتاج اقتراح:

1. المقياس الأساسي متاح في التقرير العام بعينة كافية.
2. المجموعة المرشحة عينتها كافية.
3. الفرق النسبي عن متوسط القناة ≥ `learning_min_lift` (0.05).
4. الاقتراح لا يمس هوية القناة.

الأولوية للمقياس: `retention_rate` ثم `completion_rate` ثم `engagement_rate`.

مثال:

```json
{
  "suggestion_id": "hook_style_odd_hint_retention_rate",
  "dimension": "hook_style",
  "current_value": "channel_average",
  "recommended_value": "odd_hint",
  "metric": "retention_rate",
  "baseline_value": 0.6,
  "candidate_value": 0.8,
  "relative_lift": 0.3333,
  "sample_size": 3,
  "confidence": "low",
  "rationale": "في بُعد hook_style، القيمة 'odd_hint' حققت retention_rate=0.800 مقابل متوسط القناة 0.600 على 3 فيديو (العينة الأساسية 6).",
  "affects_channel_identity": false
}
```

### الثقة

| حجم العينة | الثقة |
|---|---|
| 3–4 | `low` |
| 5–9 | `medium` |
| 10+ | `high` |

## إصدارات الاستراتيجية

```python
version = learning.commit_strategy(
    channel_id="demo-channel",
    suggestions=[suggestion],
    note="اعتماد الخطاف الفائز",
    actor="human",
)
```

- الإصدار يبدأ من 1 ويزيد.
- `previous_version` يحفظ السلسلة.
- لا يُستبدل أي إصدار سابق.
- `identity_unchanged=true`.
- أي اقتراح بـ `affects_channel_identity=true` يُرفض بـ `StrategyIdentityViolationError`.

## سير العمل

```bash
# 1. إضافة بيانات حقيقية
uv run engagement learn add --record analytics.json --data-dir data

# 2. تقرير
uv run engagement learn report --channel demo-channel --data-dir data --out report.json

# 3. اقتراحات
uv run engagement learn suggest --channel demo-channel --data-dir data --out suggestions.json

# 4. اعتماد يدوي
uv run engagement learn commit --channel demo-channel \
  --suggestion-ids "hook_style_odd_hint_retention_rate" \
  --note "اعتماد بعد مراجعة" --data-dir data

# 5. مزامنة من محرك التحليلات
uv run engagement learn sync --channel demo-channel --data-dir data --since 2026-01-01T00:00:00Z
```

## حدود المعرفة

- الارتباط ليس سببية. الاقتراح يقول «هذه المجموعة تفوقت على المتوسط في العينة»، لا «هذا التغيير سيرفع النتائج».
- المنصة قد تغيّر تعريفات المقاييس؛ سجّل `source` و`measured_at`.
- العينات الصغيرة تُعرض لكن لا تُستخدم للقرار.
- لا يغيّر النظام الاستراتيجية تلقائياً؛ القرار البشري هو الذي يعتمد الإصدار.

## مصادر بيانات حقيقية

يمكن سحب البيانات من منصة أو ملف CSV عبر:

```bash
uv run engagement learn sync --channel CHANNEL --source youtube --catalog catalog.json
uv run engagement learn sync --channel CHANNEL --source tiktok --catalog catalog.json
uv run engagement learn sync --channel CHANNEL --source instagram \
  --catalog catalog.json --ig-user-id IG_USER_ID
uv run engagement learn sync --channel CHANNEL --source csv --csv records.csv
```

- YouTube: `YOUTUBE_ACCESS_TOKEN` أو `YOUTUBE_API_KEY`. المتري `averageViewPercentage` يُخزَّن كـ`completion_rate`؛ لا يوفر هذا الـAPI مقياس احتفاظ 3 ثوانٍ، لذلك يبقى `hook_retention_3s=None`.
- TikTok: `TIKTOK_ACCESS_TOKEN`. لا يوفر إحصاءات مدة مشاهدة، لذلك تبقى القيم غير المتاحة `None`.
- Instagram: `INSTAGRAM_ACCESS_TOKEN` و`INSTAGRAM_USER_ID`. مدة المشاهدة تُحوَّل إلى `avg_watch_time_s`، ونسبة الإكمال تُحسب فقط عند توفر `duration_s` في الكتالوج.
- CSV: أعمدة معروفة فقط؛ القيم الناقصة تبقى `None`.

الكتالوج يربط معرّف الفيديو على المنصة ببيانات اللغز التي لا توفرها المنصة. لا يخترع المحرك `puzzle_type` أو `hook_style` أو مدة التفكير. راجع [production-integrations.md](production-integrations.md) و[publishing.md](publishing.md).
