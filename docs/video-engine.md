# Video engines

`ManifestVideoEngine` يكتب `plan_id.render.json`. هو مفيد للتكاملات التي تستهلك خطة الإنتاج، لكنه ليس إنتاج فيديو.

`FFmpegVideoEngine` يكتب `<plan_id>.mp4` و`<plan_id>.ffprobe.json` و`<plan_id>.render.json`. يستخدم خلفية عمودية، نصًا عربيًا، مشاهد الخطة، شريط مؤقت، ومسار صوت. يتحقق من وجود مساري الفيديو والصوت ومن أبعاد الفيديو قبل إعادة `rendered=True`.

يتم اختيار FFmpeg تلقائيًا في `build_local_engine`. لا يتغير عقد `VideoEngine`، لذلك يمكن استبدال renderer بمحرك خارجي دون تعديل planner أو gates.
