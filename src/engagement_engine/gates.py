"""Engagement quality gate: eleven checks run before a video may be exported."""

from __future__ import annotations

from .config import EngagementConfig
from .copy_library import ALLOWED_SOUNDS, ALLOWED_VISUALS
from .models import (
    CommentKind,
    ConsistencyReport,
    EngagementPlan,
    GateCheck,
    GateStatus,
    QualityGateReport,
    ScenePurpose,
)
from .text import (
    contrast_ratio,
    longest_line_chars,
    normalize_for_match,
    starts_with_banned_opening,
    word_count,
)

_CHALLENGE_MARKERS = (
    "هل",
    "اين",
    "كم",
    "ما",
    "تحد",
    "لغز",
    "اكتشف",
    "جرب",
    "خطا",
    "مختلف",
    "مخفي",
    "تستطيع",
    "تقدر",
)
_COMMENT_MARKERS = ("اكتب", "شارك", "ناقش", "عل ق", "التعليقات", "اجابتك")

_TITLES = {
    "hook_attention": "الخطاف خلال أول ثانيتين",
    "silent_viewing": "الفهم دون صوت",
    "text_legibility_safe_zone": "وضوح النص والمنطقة الآمنة",
    "thinking_time": "وقت التفكير",
    "pacing": "إيقاع الفيديو",
    "solution_correctness": "صحة الحل ووضوحه",
    "comment_opportunity": "فرصة التعليق",
    "share_invitation": "دعوة المشاركة",
    "smart_loop": "الحلقة الذكية",
    "debate_fairness": "عدالة التفصيلة الخادعة",
    "channel_consistency": "اتساق هوية القناة",
}

_REMEDIATION = {
    "hook_attention": "ابدأ بالتحدي فوراً، واحذف التحية أو الشعار، واجعل التحدي مرئياً قبل 2000ms.",
    "silent_viewing": "أضف السؤال والخيارات والمؤقت والإجابة والشرح كنصوص على الشاشة، وأضف ترجمة عند وجود تعليق صوتي.",
    "text_legibility_safe_zone": "كبّر الخط، ارفع التباين إلى 4.5:1 على الأقل، وأعد وضع النص داخل المنطقة الآمنة.",
    "thinking_time": "اجعل وقت التفكير بين 3 و5 ثوانٍ مع عداد بصري متحرك.",
    "pacing": "أضف حركة أو تغييراً بصرياً، واحذف الفترات الفارغة، وأغلق أي مشهد ثابت طويل.",
    "solution_correctness": "تحقق من الإجابة قبل الإنتاج، واعرض الحل بوضوح، واذكر الإجابات المتعددة إن وجدت.",
    "comment_opportunity": "اطرح سؤالاً محدداً يدعو لكتابة الإجابة أو وقت الحل أو طريقة الحل.",
    "share_invitation": "أضف دعوة قصيرة للمشاركة بعد كشف الحل، وغيّر صياغتها بين الفيديوهات.",
    "smart_loop": "اعرض لغزاً إضافياً دون كشف حله، واطلب الإجابة في التعليقات، واربط النهاية ببداية الفيديو.",
    "debate_fairness": "احذف التفصيلة الخادعة أو اجعلها قابلة للحل وموثقة، واذكر كل الإجابات الصحيحة.",
    "channel_consistency": "راجع هوية القناة والنبرة والخطوط قبل التصدير.",
}


class EngagementQualityGate:
    def __init__(self, config: EngagementConfig | None = None) -> None:
        self.config = config or EngagementConfig()

    def evaluate(
        self,
        plan: EngagementPlan,
        consistency: ConsistencyReport | None = None,
    ) -> QualityGateReport:
        checks = [
            self._hook(plan),
            self._silent_viewing(plan),
            self._legibility(plan),
            self._thinking_time(plan),
            self._pacing(plan),
            self._solution(plan),
            self._comment(plan),
            self._share(plan),
            self._loop(plan),
            self._debate(plan),
        ]
        if consistency is not None:
            checks.append(self._consistency(consistency))
        return self._report(plan, checks)

    # ------------------------------------------------------------------ hook
    def _hook(self, plan: EngagementPlan) -> GateCheck:
        cfg = self.config
        issues: list[str] = []
        warnings: list[str] = []
        hook = plan.hook

        if hook.starts_at_ms > cfg.hook_must_start_by_ms:
            issues.append(
                f"الخطاف يبدأ عند {hook.starts_at_ms}ms بدل {cfg.hook_must_start_by_ms}ms"
            )
        if hook.challenge_visible_by_ms > cfg.hook_window_ms:
            issues.append(
                f"التحدي يظهر عند {hook.challenge_visible_by_ms}ms بعد نافذة {cfg.hook_window_ms}ms"
            )
        if not hook.on_screen:
            issues.append("الخطاف غير معروض على الشاشة")
        banned = starts_with_banned_opening(hook.text, cfg.banned_openings)
        if banned:
            issues.append(f"الخطاف يبدأ بتحية أو مقدمة: {banned}")
        if word_count(hook.text) > cfg.hook_max_words:
            issues.append(f"الخطاف أطول من {cfg.hook_max_words} كلمات")
        if not hook.visual_action:
            issues.append("لا يوجد إجراء بصري للخطاف")
        if not hook.sound_effect:
            issues.append("لا يوجد مؤثر صوتي للخطاف")
        if hook.visual_action not in ALLOWED_VISUALS:
            warnings.append(f"إجراء بصري غير معروف: {hook.visual_action}")
        if hook.sound_effect not in ALLOWED_SOUNDS:
            warnings.append(f"مؤثر صوتي غير معروف: {hook.sound_effect}")
        normalized = normalize_for_match(hook.text)
        if not any(marker in normalized for marker in _CHALLENGE_MARKERS):
            warnings.append("نص الخطاف لا يحتوي صيغة تحدٍ واضحة")

        return self._check("hook_attention", issues, warnings, plan)

    # -------------------------------------------------------- silent viewing
    def _silent_viewing(self, plan: EngagementPlan) -> GateCheck:
        spec = plan.silent_viewing
        roles = [element.role.value for element in spec.elements]
        issues: list[str] = []
        warnings: list[str] = []

        if not spec.question_text.strip():
            issues.append("السؤال غير مكتوب")
        if not spec.answer_text.strip():
            issues.append("الإجابة غير مكتوبة على الشاشة")
        if not spec.explanation_text.strip():
            issues.append("الشرح غير مكتوب على الشاشة")
        if not spec.timer_visual:
            issues.append("المؤقت غير مرئي")
        if spec.has_voiceover and not (spec.captions_text or "").strip():
            issues.append("يوجد تعليق صوتي بدون ترجمة نصية")
        if spec.options and "instruction" not in roles:
            issues.append("الخيارات معروضة بدون تعليمات مكتوبة")
        if spec.options and roles.count("option") < len(spec.options):
            issues.append("بعض الخيارات غير معروضة كنص")
        for required in ("hook", "question", "timer", "answer", "explanation", "cta"):
            if required not in roles:
                issues.append(f"عنصر نصي مطلوب غير موجود: {required}")
        if spec.has_voiceover and "caption" not in roles:
            warnings.append("الترجمة النصية موجودة لكنها ليست عنصراً مرئياً")
        if normalize_for_match(spec.question_text) != normalize_for_match(
            plan.main_question
        ):
            issues.append("نص السؤال في وضع الصامت لا يطابق السؤال الرئيسي")
        if normalize_for_match(spec.answer_text) != normalize_for_match(
            plan.reveal.text
        ):
            warnings.append("نص الإجابة المرئي يختلف عن نص الكشف")
        if normalize_for_match(spec.explanation_text) != normalize_for_match(
            plan.explanation.text
        ):
            warnings.append("نص الشرح المرئي يختلف عن الشرح الرئيسي")

        return self._check("silent_viewing", issues, warnings, plan)

    # ------------------------------------------------------------ legibility
    def _legibility(self, plan: EngagementPlan) -> GateCheck:
        cfg = self.config
        issues: list[str] = []
        warnings: list[str] = []
        left = cfg.safe_side_pct
        right = 1 - cfg.safe_side_pct
        top = cfg.safe_top_pct
        bottom = 1 - cfg.safe_bottom_pct

        for element in plan.silent_viewing.elements:
            role = element.role.value
            minimum_font = cfg.font_min_for_role(role)
            if element.font_px < minimum_font:
                issues.append(
                    f"{role}: خط {element.font_px}px أصغر من {minimum_font}px"
                )
            ratio = contrast_ratio(element.foreground_hex, element.background_hex)
            if ratio < cfg.min_contrast_ratio:
                issues.append(
                    f"{role}: تباين {ratio:.2f}:1 أقل من {cfg.min_contrast_ratio:.1f}:1"
                )
            if (
                element.x < left - 1e-6
                or element.x + element.width > right + 1e-6
                or element.y < top - 1e-6
                or element.y + element.height > bottom + 1e-6
            ):
                issues.append(f"{role}: النص خارج المنطقة الآمنة")
            if longest_line_chars(element.text) > cfg.max_chars_per_line:
                issues.append(f"{role}: سطر أطول من {cfg.max_chars_per_line} حرفاً")
            lines = len([line for line in element.text.splitlines() if line.strip()])
            if lines > cfg.max_text_lines:
                issues.append(f"{role}: {lines} أسطر أكثر من {cfg.max_text_lines}")
            if not element.text.strip():
                issues.append(f"{role}: نص فارغ")

        option_count = sum(
            1
            for element in plan.silent_viewing.elements
            if element.role.value == "option"
        )
        if option_count > cfg.max_options:
            warnings.append(
                f"عدد الخيارات المرئية {option_count} أكبر من {cfg.max_options}"
            )

        return self._check("text_legibility_safe_zone", issues, warnings, plan)

    # --------------------------------------------------------- thinking time
    def _thinking_time(self, plan: EngagementPlan) -> GateCheck:
        cfg = self.config
        thinking = plan.thinking_time
        issues: list[str] = []
        warnings: list[str] = []

        if thinking.seconds < cfg.thinking_min_s:
            issues.append(
                f"وقت التفكير {thinking.seconds}s أقل من {cfg.thinking_min_s}s"
            )
        if thinking.seconds > cfg.thinking_max_s:
            issues.append(
                f"وقت التفكير {thinking.seconds}s أكبر من {cfg.thinking_max_s}s"
            )
        if thinking.counter_style not in {"ring", "bar", "countdown"}:
            issues.append(f"نمط العداد غير معروف: {thinking.counter_style}")
        if plan.difficulty >= 4 and not thinking.prompt_text:
            warnings.append("لغز صعب بدون عبارة «أوقف الفيديو وفكر»")
        if thinking.prompt_text and word_count(thinking.prompt_text) > 8:
            warnings.append("عبارة التفكير طويلة")

        return self._check("thinking_time", issues, warnings, plan)

    # ---------------------------------------------------------------- pacing
    def _pacing(self, plan: EngagementPlan) -> GateCheck:
        cfg = self.config
        pacing = plan.pacing
        scenes = pacing.scenes
        issues: list[str] = []
        warnings: list[str] = []

        if pacing.duration_s > cfg.max_duration_s:
            issues.append(
                f"مدة الفيديو {pacing.duration_s}s تتجاوز {cfg.max_duration_s}s"
            )
        if abs(pacing.duration_s - scenes[-1].end_s) > cfg.max_gap_s:
            issues.append("مدة الفيديو لا تطابق نهاية آخر مشهد")
        if scenes[0].start_s > cfg.max_gap_s:
            issues.append("الفيديو لا يبدأ فوراً")
        for index, scene in enumerate(scenes):
            duration = scene.end_s - scene.start_s
            if not scene.adds_value:
                issues.append(f"مشهد بلا قيمة مضافة: {scene.purpose.value}")
            if not scene.visual_change and duration > cfg.max_static_scene_s:
                issues.append(
                    f"مشهد ثابت {duration:.2f}s أطول من {cfg.max_static_scene_s}s: {scene.purpose.value}"
                )
            if index:
                gap = scene.start_s - scenes[index - 1].end_s
                if gap > cfg.max_gap_s:
                    issues.append(f"فترة انتظار {gap:.2f}s بين مشهدين")
                if gap < -1e-6:
                    issues.append(f"تداخل بين مشهدين عند {scene.start_s:.2f}s")

        visual_changes = sum(1 for scene in scenes if scene.visual_change)
        rate = visual_changes / pacing.duration_s * 10
        if rate < cfg.min_visual_changes_per_10s:
            issues.append(
                f"تغييرات بصرية {rate:.1f} لكل 10 ثوانٍ أقل من {cfg.min_visual_changes_per_10s}"
            )

        purposes = {scene.purpose for scene in scenes}
        for required in (
            ScenePurpose.HOOK,
            ScenePurpose.QUESTION,
            ScenePurpose.THINK,
            ScenePurpose.REVEAL,
            ScenePurpose.EXPLANATION,
            ScenePurpose.COMMENT,
            ScenePurpose.SHARE,
        ):
            if required not in purposes:
                issues.append(f"مرحلة مطلوبة غير موجودة: {required.value}")

        reveal_scene = next(
            (s for s in scenes if s.purpose == ScenePurpose.REVEAL), None
        )
        if reveal_scene and not (
            reveal_scene.start_s <= plan.reveal.at_s <= reveal_scene.end_s
        ):
            issues.append("لحظة كشف الحل خارج مشهد الكشف")
        share_scene = next((s for s in scenes if s.purpose == ScenePurpose.SHARE), None)
        if share_scene and not (
            share_scene.start_s <= plan.share_trigger.at_s <= share_scene.end_s
        ):
            warnings.append("لحظة المشاركة خارج مشهد المشاركة")

        if any(not scene.description.strip() for scene in scenes):
            warnings.append("بعض المشاهد بدون وصف وظيفي")

        return self._check("pacing", issues, warnings, plan)

    # ------------------------------------------------------------- solution
    def _solution(self, plan: EngagementPlan) -> GateCheck:
        cfg = self.config
        issues: list[str] = []
        warnings: list[str] = []
        accepted = [normalize_for_match(answer) for answer in plan.accepted_answers]
        reveal_answer = normalize_for_match(plan.reveal.answer)

        if not plan.solution_verified:
            issues.append("حل اللغز غير موثق")
        if not accepted:
            issues.append("لا توجد إجابات مقبولة موثقة")
        elif reveal_answer not in accepted:
            issues.append("الإجابة المعروضة ليست ضمن الإجابات المقبولة")
        if reveal_answer not in normalize_for_match(plan.reveal.text):
            issues.append("نص الكشف لا يعرض الإجابة")
        if not plan.reveal.clear:
            issues.append("لحظة الكشف غير واضحة")
        if not plan.explanation.text.strip():
            issues.append("لا يوجد شرح بصري")
        if word_count(plan.explanation.text) > cfg.max_explanation_words:
            issues.append(f"الشرح أطول من {cfg.max_explanation_words} كلمة")
        if plan.multiple_valid_answers:
            if len(plan.accepted_answers) < 2:
                issues.append("اللغز يقبل إجابات متعددة لكن الإجابات الأخرى غير موثقة")
            if not plan.reveal.acknowledges_multiple_answers:
                issues.append("الكشف لا يذكر وجود إجابات صحيحة أخرى")
        if plan.reveal.at_s < 0:
            issues.append("لحظة الكشف غير صالحة")

        return self._check("solution_correctness", issues, warnings, plan)

    # -------------------------------------------------------------- comment
    def _comment(self, plan: EngagementPlan) -> GateCheck:
        cfg = self.config
        prompt = plan.comment_prompt
        issues: list[str] = []
        warnings: list[str] = []
        normalized = normalize_for_match(prompt.text)

        if word_count(prompt.text) > cfg.comment_max_words:
            issues.append(f"دعوة التعليق أطول من {cfg.comment_max_words} كلمة")
        if prompt.fabricated_claim:
            issues.append("دعوة التعليق تستخدم ادعاءً زائفاً")
        if not prompt.respectful:
            issues.append("دعوة التعليق غير محترمة")
        if not any(marker in normalized for marker in _COMMENT_MARKERS):
            warnings.append("دعوة التعليق لا تطلب إجراءً واضحاً")
        if (
            plan.extra_puzzle is not None
            and prompt.kind != CommentKind.EXTRA_PUZZLE_ANSWER
        ):
            warnings.append("يوجد لغز إضافي لكن دعوة التعليق لا تطلبه")
        if plan.extra_puzzle is None and prompt.kind == CommentKind.EXTRA_PUZZLE_ANSWER:
            issues.append("دعوة التعليق تطلب لغزاً إضافياً غير موجود")
        answer = normalize_for_match(plan.reveal.answer)
        if len(answer) > 2 and answer in normalized:
            warnings.append("دعوة التعليق قد تكشف الإجابة")

        return self._check("comment_opportunity", issues, warnings, plan)

    # ---------------------------------------------------------------- share
    def _share(self, plan: EngagementPlan) -> GateCheck:
        cfg = self.config
        share = plan.share_trigger
        issues: list[str] = []
        warnings: list[str] = []

        if word_count(share.text) > cfg.share_max_words:
            issues.append(f"دعوة المشاركة أطول من {cfg.share_max_words} كلمة")
        minimum = plan.reveal.at_s + cfg.share_min_gap_after_reveal_s
        if share.at_s < minimum:
            issues.append("دعوة المشاركة تقطع لحظة كشف الحل")
        if share.at_s > plan.pacing.duration_s:
            issues.append("دعوة المشاركة خارج مدة الفيديو")
        if plan.pacing.duration_s - share.at_s > 5.0:
            warnings.append("دعوة المشاركة ليست قرب نهاية الفيديو")
        if normalize_for_match(share.text) == normalize_for_match(
            plan.comment_prompt.text
        ):
            warnings.append("دعوة المشاركة مكررة مع دعوة التعليق")

        return self._check("share_invitation", issues, warnings, plan)

    # ----------------------------------------------------------------- loop
    def _loop(self, plan: EngagementPlan) -> GateCheck:
        cfg = self.config
        extra = plan.extra_puzzle
        if extra is None:
            return self._check("smart_loop", [], [], plan)

        issues: list[str] = []
        warnings: list[str] = []
        explanation_scene = next(
            (s for s in plan.pacing.scenes if s.purpose == ScenePurpose.EXPLANATION),
            None,
        )
        if extra.solution_revealed:
            issues.append("حل اللغز الإضافي مكشوف داخل الفيديو")
        if extra.hides_main_solution:
            issues.append("اللغز الإضافي يخفي حل اللغز الرئيسي")
        if explanation_scene and extra.starts_at_s < explanation_scene.end_s:
            issues.append("اللغز الإضافي يبدأ قبل انتهاء شرح الحل الرئيسي")
        if extra.starts_at_s > plan.pacing.duration_s:
            issues.append("اللغز الإضافي خارج مدة الفيديو")
        if not any(
            marker in normalize_for_match(extra.prompt) for marker in _COMMENT_MARKERS
        ):
            issues.append("اللغز الإضافي لا يطلب الإجابة في التعليقات")
        if len(extra.options) > cfg.max_options:
            warnings.append("اللغز الإضافي يحتوي خيارات أكثر من الحد")
        if normalize_for_match(extra.text) == normalize_for_match(plan.main_question):
            issues.append("اللغز الإضافي يكرر اللغز الرئيسي")
        if not extra.loop_motif.strip() or not extra.transition.strip():
            issues.append("لا يوجد رابط بصري بين النهاية والبداية")
        if word_count(extra.text) > 25:
            warnings.append("نص اللغز الإضافي طويل")

        return self._check("smart_loop", issues, warnings, plan)

    # --------------------------------------------------------------- debate
    def _debate(self, plan: EngagementPlan) -> GateCheck:
        debate = plan.debate
        if debate is None:
            return self._check("debate_fairness", [], [], plan)

        issues: list[str] = []
        warnings: list[str] = []
        if not debate.fair:
            issues.append("التفصيلة الخادعة غير عادلة")
        if not debate.solvable:
            issues.append("اللغز غير قابل للحل")
        if not debate.answer_verified:
            issues.append("إجابة التفصيلة غير موثقة")
        if debate.misleading:
            issues.append("التفصيلة تعتمد على تضليل متعمد")
        if debate.intentional_wrong_solution:
            issues.append("يوجد حل خاطئ متعمد")
        if debate.multiple_valid_answers and len(debate.accepted_answers) < 2:
            issues.append("توجد إجابات متعددة غير موثقة")
        if debate.ambiguity_reason:
            if debate.fair:
                warnings.append("يوجد سبب غموض موثق، راجع الصياغة")
            else:
                issues.append("الغموض ناتج عن صياغة غير عادلة")
        if word_count(debate.description) > 30:
            warnings.append("وصف التفصيلة الخادعة طويل")

        return self._check("debate_fairness", issues, warnings, plan)

    # ---------------------------------------------------------- consistency
    def _consistency(self, report: ConsistencyReport) -> GateCheck:
        issues = [
            f"{issue.code}: {issue.message}"
            for issue in report.issues
            if issue.blocking
        ]
        warnings = [
            f"{issue.code}: {issue.message}"
            for issue in report.issues
            if not issue.blocking
        ]
        return GateCheck(
            check_id="channel_consistency",
            title=_TITLES["channel_consistency"],
            status=(
                GateStatus.FAIL
                if issues
                else GateStatus.WARN
                if warnings
                else GateStatus.PASS
            ),
            blocking=True,
            detail="؛ ".join(issues + warnings)
            if issues or warnings
            else "متوافق مع هوية القناة",
            remediation=_REMEDIATION["channel_consistency"] if issues else None,
        )

    # ------------------------------------------------------------- helpers
    def _is_applicable(self, check_id: str, plan: EngagementPlan) -> bool:
        if check_id == "smart_loop":
            return plan.extra_puzzle is not None
        if check_id == "debate_fairness":
            return plan.debate is not None
        return True

    def _is_blocking(self, check_id: str, plan: EngagementPlan) -> bool:
        if check_id == "channel_consistency":
            return True
        if check_id in {"smart_loop", "debate_fairness"}:
            return self._is_applicable(check_id, plan)
        return check_id in self.config.blocking_checks

    def _check(
        self,
        check_id: str,
        issues: list[str],
        warnings: list[str],
        plan: EngagementPlan,
    ) -> GateCheck:
        if issues:
            status = GateStatus.FAIL
            detail = "؛ ".join(issues)
        elif warnings:
            status = GateStatus.WARN
            detail = "؛ ".join(warnings)
        else:
            status = GateStatus.PASS
            detail = "ناجح"
        return GateCheck(
            check_id=check_id,
            title=_TITLES[check_id],
            status=status,
            blocking=self._is_blocking(check_id, plan),
            detail=detail,
            remediation=_REMEDIATION[check_id] if status != GateStatus.PASS else None,
        )

    def _report(
        self, plan: EngagementPlan, checks: list[GateCheck]
    ) -> QualityGateReport:
        applicable = [
            check
            for check in checks
            if check.check_id == "channel_consistency"
            or self._is_applicable(check.check_id, plan)
        ]
        values = {
            GateStatus.PASS: 1.0,
            GateStatus.WARN: 0.5,
            GateStatus.FAIL: 0.0,
        }
        score = (
            round(
                sum(values[check.status] for check in applicable) / len(applicable), 3
            )
            if applicable
            else 0.0
        )
        blocking_failures = [
            check.check_id
            for check in checks
            if check.status == GateStatus.FAIL and check.blocking
        ]
        return QualityGateReport(
            plan_id=plan.plan_id,
            passed=not blocking_failures,
            score=score,
            checks=checks,
            blocking_failures=blocking_failures,
        )
