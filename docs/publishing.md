# النشر والجدولة

يدعم المستودع نشر الفيديو النهائي إلى YouTube Shorts وTikTok وInstagram Reels، مع تشغيل تجريبي آمن وجدولة دائمة.

## تشغيل تجريبي

```bash
uv run engagement publish \
  --platform youtube \
  --video out/plan.mp4 \
  --title "هل تستطيع حل اللغز؟" \
  --hashtag "#لغز" \
  --dry-run \
  --data-dir data
```

التشغيل التجريبي يتحقق من وجود MP4 وبنية `ftyp`، ويكتب إيصالاً في `out/dry-run/`. لا يتصل بأي منصة.

## متغيرات البيئة

| المنصة | المتغيرات |
|---|---|
| YouTube | `YOUTUBE_ACCESS_TOKEN` |
| TikTok | `TIKTOK_ACCESS_TOKEN` |
| Instagram | `INSTAGRAM_ACCESS_TOKEN` و`INSTAGRAM_USER_ID` (أو `--ig-user-id`) |

لا تُخزَّن هذه المتغيرات في المستودع. استخدم مدير أسرار أو بيئة التشغيل.

## YouTube Shorts

1. `POST https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status`
2. قراءة ترويسة `Location`.
3. `PUT` لملف MP4 إلى رابط الرفع.
4. إرجاع `video_id` ورابط `youtube.com/shorts/{id}`.

## TikTok

1. `POST /v2/post/publish/video/init/` مع `FILE_UPLOAD`.
2. `PUT` إلى `upload_url` مع `Content-Range`.
3. استطلاع `/v2/post/publish/status/fetch/` حتى `PUBLISH_COMPLETE`.
4. رفض النشر عند `FAILED` أو انتهاء المحاولات.

## Instagram Reels

Instagram Graph API لا يقبل رفع ملف محلي مباشرة في هذا العميل. يجب توفير `--video-url` عاماً عبر HTTPS.

الخطوات: إنشاء حاوية `REELS`، استطلاع `status_code` حتى `FINISHED`، ثم `media_publish`. إذا لم يصل إلى `FINISHED` تُرفض العملية ولا يُدّعى نجاحها.

## الجدولة

```bash
uv run engagement schedule add ... --run-at "2026-12-10T18:00:00+00:00"
uv run engagement schedule list --data-dir data
uv run engagement schedule run --data-dir data
uv run engagement schedule cancel --data-dir data --post-id ...
```

الطابور محفوظ في `data/scheduling/queue.json`. الحالات: `pending`، `running`، `published`، `failed`. عند الفشل يعاد المحاولة بتراجع أسّي حتى `max_attempts` (3 افتراضياً). كل نشر ناجح يُسجَّل في `data/publishing/receipts.jsonl` مع مفتاح تكرار يمنع النشر المزدوج.

## قيود مقصودة

- لا يتم نشر فيديو غير موجود أو غير صالح كـMP4.
- لا يتم ادعاء نجاح عند رد غير مكتمل.
- جدولة المنصات لا تعني أن المنصة قبلت الفيديو؛ الإيصال يعكس رد المنصة الفعلي.
