# Integration guide

يمكن ربط محرك فيديو آخر بتطبيق `VideoEngine` الموجود في `integrations/protocols.py`. يجب أن يعيد `RenderResult(rendered=True, output_path=...)` فقط بعد إنتاج الملف والتحقق منه.

للتشغيل المحلي تستخدم `build_local_engine(data_dir, puzzles, output_dir=...)`. هذا المسار يستخدم `FFmpegVideoEngine`. إذا احتاج التكامل إلى manifest فقط، يمكن حقن `ManifestVideoEngine` صراحةً في `EngagementEngine`.

لا يغيّر renderer هوية القناة. الهوية تدخل عبر `BasicConsistencyEngine` أو محرك اتساق خارجي، وأي مشكلة حاجبة توقف الإنتاج قبل FFmpeg.
