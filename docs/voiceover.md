# التعليق الصوتي والترجمة

المحرك يبني نصاً عربياً متزامناً مع مشاهد الخطة، ويخلطه مع المؤثرات الصوتية، ثم يمرر المسار النهائي إلى محرك الفيديو.

## بناء النص

`build_voiceover_script(plan)` ينتج مقاطع للخطاف، السؤال والخيارات، التلميح، كشف الحل، الشرح، اللغز الإضافي، التعليق، والمشاركة. لا يتضمن النص حل اللغز الإضافي؛ تبقى الحلقة مفتوحة.

## المزودات

- `EdgeTTSProvider`: يستخدم `edge-tts` عند تثبيت الإضافة الاختيارية:

```bash
uv sync --extra video --extra tts
uv run engagement demo --video --edge-tts
```

- `CommandTTSProvider`: يغلّف أي أداة محلية تقبل ملف نص وتنتج ملف صوت:

```bash
uv run engagement voice --plan out/plan.json --out out/voice.wav \
  --tts-command "espeak-ng -v ar -f {text_file} -w {output}"
```

الـplaceholders المتاحة: `{text_file}` و`{output}` و`{voice}` و`{rate}`.

## الدمج

`VoiceoverRenderer` يحوّل كل مقطع إلى WAV أحادي 44.1kHz، يضعه عند بداية المشهد، يمنع التجاوز، ويطبق حماية من القص. `mix_wav_files` يدمج المؤثرات مع التعليق. `VoiceoverVideoEngine` ينتج MP4 النهائي بالمسار المدمج.

## الحدود

- Edge TTS يحتاج اتصالاً بالشبكة؛ عند فشله يعيد المحرك `rendered=false` ولا يدّعي النجاح.
- جودة النطق تعتمد على المزود. المحرك لا يدّعي أنه ينتج تعليقاً بشرياً.
- الترجمة النصية تظهر في طبقة الفيديو عند تفعيل `voiceover` في الخطة.
