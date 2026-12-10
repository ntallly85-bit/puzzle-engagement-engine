# Architecture

## Pipeline

`PuzzleBrief` → `verify_solution` → `EngagementPlanner` → `ChannelConsistencyEngine` → `EngagementQualityGate` → mechanical repair → `VideoEngine.render` → metadata → channel memory.

## Video adapters

`ManifestVideoEngine` هو Reference Adapter يحفظ الخطة بصيغة JSON ولا يدعي إنتاج فيديو. `FFmpegVideoEngine` هو adapter إنتاجي مستقل في `src/engagement_engine/video.py`. يستخدم FFmpeg وffprobe من النظام، ولا يضيف خدمة مدفوعة أو اعتمادًا على Puzzle Studio.

## Rendering contract

يأخذ renderer كائن `EngagementPlan`. ينشئ خلفية 9:16، يضيف النص العربي من ملفات UTF-8، يضع المشاهد حسب `ScenePurpose`، يرسم شريط التفكير، ويضيف مسارًا صوتيًا. بعد التصدير يفحص وجود مسار فيديو وصوت وأبعاد 1080×1920 عبر ffprobe. يعيد `RenderResult` مع ملف MP4 وملف probe وmanifest.

## Platform boundary

المعالجة كلها متتابعة ولا تفترض GPU. يمكن تمرير مساري FFmpeg وffprobe وخط مختلف إلى `FFmpegVideoEngine`، لذلك لا تعتمد المنصة على مسار Linux ثابت سوى قيمة الخط الافتراضية.
