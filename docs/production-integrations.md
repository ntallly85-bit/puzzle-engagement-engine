# تكامل الإنتاج مع Puzzle Studio

هذا المستند يوضح العقد الفعلي بين المحرك ومحركات Puzzle Studio عبر HTTP. المحولات موجودة في `engagement_engine.integrations.puzzle_studio`، وتبني محركاً كاملاً عبر `build_remote_engine`.

## الإعداد

```python
from engagement_engine import build_remote_engine
from engagement_engine.integrations.puzzle_studio import PuzzleStudioSettings

settings = PuzzleStudioSettings(
    base_url="https://puzzle-studio.internal",
    token="...",
)
engine = build_remote_engine(settings, "data")
result = engine.produce("puzzle-123")
```

أو من واجهة الأوامر:

```bash
uv run engagement remote \
  --studio-url https://puzzle-studio.internal \
  --token "$PUZZLE_STUDIO_TOKEN" \
  --puzzle-id puzzle-123 \
  --data-dir data \
  --out out/production.json
```

## عقد النقاط

كل الطلبات والردود JSON بترميز UTF-8. الترتيب التالي هو ترتيب الاستدعاء داخل `EngagementEngine.produce`:

| المحرك | الطلب | الرد المتوقع |
|---|---|---|
| Puzzle Intelligence | `GET /v1/puzzles/{id}` | `{"puzzle": PuzzleBrief}` أو كائن اللغز مباشرة |
| Puzzle Intelligence | `POST /v1/puzzles/{id}/verify` | `{"verification": SolutionVerification}` |
| Hook Intelligence | `POST /v1/hooks` | `{"hooks": [HookProposal]}` |
| Story Engine | `POST /v1/story/beats` | `{"beats": ["..."]}` |
| Emoji & Motion | `POST /v1/motion/cues` | `{"cues": ["..."]}` |
| Consistency | `POST /v1/consistency/check` | `{"report": ConsistencyReport}` |
| Quality Assurance | `POST /v1/qa/audit` | `{"report": ConsistencyReport}` |
| Metadata | `POST /v1/metadata` | `{"metadata": VideoMetadata}` |
| Video Engine | `POST /v1/videos/render` | `{"render": RenderResult}` |

عند غياب `verification.verified=true` يتوقف الإنتاج. لا يعتمد المحرك على الحقل النصي وحده؛ يتحقق من البنية، ويسجل البصمة والتوقيع في سجل التحقق.

## الأمان والتشغيل

- ضع التوكن في متغير بيئة أو مدير أسرار، ولا تكتبه في المستودع.
- استخدم HTTPS في الإنتاج. `PuzzleStudioSettings` يرفض أي مخطط غير `http/https`.
- المحول لا يعيد طباعة جسم استجابة كامل عند الخطأ؛ يحتفظ بآخر 2000 حرف فقط.
- إعادة المحاولة تحدث فقط لأخطاء الشبكة و`429` و`5xx` للطلبات القابلة للتكرار. طلبات `POST` غير القابلة للتكرار لا تُعاد تلقائياً.
- `GET` و`POST` القابلة للتكرار تُعاد حتى مرتين افتراضياً مع تراجع أسّي واحترام `Retry-After`.

## التحقق من النتيجة

بعد النجاح يصبح `ProductionResult.verification` متاحاً، ويحتوي على:

- `verifier` و`reason` و`verified_answers`.
- `puzzle_digest` (SHA-256 لبيانات اللغز).
- `signature` (HMAC-SHA256 للسجل).
- `evidence` الذي يوضح الفحوص التي مرت.

السجل محلي في `data/verification/ledger.jsonl`، ومفتاح التوقيع في `data/verification/key` بصلاحية `0600`. لا تنسخ المفتاح إلى المستودع.

## ما لا يفعله المحول

- لا يخترع لغزاً أو إجابة إذا أعادت الخدمة حقولاً ناقصة.
- لا يعتبر `solution_verified=true` وحده دليلاً كافياً.
- لا يعيد المحاولة على طلب نشر أو رفع غير قابل للتكرار.
- لا يغيّر هوية القناة تلقائياً.
