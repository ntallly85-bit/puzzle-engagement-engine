"""Best-effort mechanical repairs applied before a plan is re-gated."""

from __future__ import annotations

from .config import EngagementConfig
from .copy_library import (
    ALLOWED_SOUNDS,
    ALLOWED_VISUALS,
    COMMENT_VARIANTS,
    SHARE_VARIANTS,
    HookLibrary,
)
from .models import (
    CommentKind,
    EngagementPlan,
    RepairAction,
    Scene,
    ScenePurpose,
    TextElement,
    TextRole,
)
from .planner import make_text_element
from .text import (
    longest_line_chars,
    normalize_for_match,
    starts_with_banned_opening,
    word_count,
    wrap_text,
)

_COMMENT_MARKERS = ("اكتب", "شارك", "ناقش", "التعليقات", "اجابتك")


def repair_plan(
    plan: EngagementPlan, config: EngagementConfig | None = None
) -> tuple[EngagementPlan, list[RepairAction]]:
    """Return a repaired copy of the plan plus the list of applied fixes."""
    cfg = config or EngagementConfig()
    repaired = plan.model_copy(deep=True)
    actions: list[RepairAction] = []

    _repair_hook(repaired, cfg, actions)
    _repair_thinking_time(repaired, cfg, actions)
    _repair_share_copy(repaired, cfg, actions)
    _repair_comment(repaired, cfg, actions)
    _repair_extra_puzzle(repaired, cfg, actions)
    _repair_debate(repaired, actions)
    _repair_captions(repaired, cfg, actions)
    _repair_share_position(repaired, cfg, actions)
    _repair_text_elements(repaired, cfg, actions)
    _close_pacing_gaps(repaired, actions)
    _resync_moments(repaired)
    return repaired, actions


def _repair_hook(
    plan: EngagementPlan, cfg: EngagementConfig, actions: list[RepairAction]
) -> None:
    hook = plan.hook
    banned = starts_with_banned_opening(hook.text, cfg.banned_openings)
    too_long = word_count(hook.text) > cfg.hook_max_words
    if banned or too_long:
        replacement = next(
            (
                template
                for template in HookLibrary().generic
                if word_count(template.text) <= cfg.hook_max_words
                and starts_with_banned_opening(template.text, cfg.banned_openings)
                is None
            ),
            None,
        )
        if replacement is not None:
            hook.text = replacement.text
            hook.style = replacement.style
            hook.visual_action = replacement.visual_action
            hook.sound_effect = replacement.sound_effect
            actions.append(
                RepairAction(
                    code="hook_replaced",
                    description="استُبدل الخطاف بخطاف قصير بلا تحية",
                )
            )
    if hook.starts_at_ms > cfg.hook_must_start_by_ms:
        hook.starts_at_ms = 0
        actions.append(
            RepairAction(code="hook_start", description="بدأ الفيديو بالخطاف فوراً")
        )
    if hook.challenge_visible_by_ms > cfg.hook_window_ms:
        hook.challenge_visible_by_ms = 150
        actions.append(
            RepairAction(
                code="hook_visibility", description="عُرض التحدي قبل نافذة الثانيتين"
            )
        )
    if hook.visual_action not in ALLOWED_VISUALS:
        hook.visual_action = "sudden_zoom"
        actions.append(
            RepairAction(code="hook_visual", description="استُبدل الإجراء البصري")
        )
    if hook.sound_effect not in ALLOWED_SOUNDS:
        hook.sound_effect = "whoosh"
        actions.append(
            RepairAction(code="hook_sound", description="استُبدل المؤثر الصوتي")
        )


def _repair_thinking_time(
    plan: EngagementPlan, cfg: EngagementConfig, actions: list[RepairAction]
) -> None:
    old = plan.thinking_time.seconds
    new = round(min(cfg.thinking_max_s, max(cfg.thinking_min_s, old)), 1)
    if abs(new - old) < 1e-9:
        return
    scenes = plan.pacing.scenes
    think_indices = [
        index
        for index, scene in enumerate(scenes)
        if scene.purpose == ScenePurpose.THINK
    ]
    if not think_indices:
        plan.thinking_time.seconds = new
        actions.append(
            RepairAction(
                code="thinking_time", description="عُدّل وقت التفكير إلى النطاق المسموح"
            )
        )
        return

    first, last = think_indices[0], think_indices[-1]
    think_start = scenes[first].start_s
    think_end_before = scenes[last].end_s
    delta = round(new - old, 2)
    for index in range(last + 1, len(scenes)):
        scenes[index] = _shift_scene(scenes[index], delta)

    rebuilt: list[Scene] = []
    cursor = think_start
    remaining = new
    while remaining > 1e-6:
        step = min(1.0, round(remaining, 2))
        rebuilt.append(
            Scene(
                purpose=ScenePurpose.THINK,
                start_s=round(cursor, 2),
                end_s=round(cursor + step, 2),
                adds_value=True,
                visual_change=True,
                description="عداد دائري متحرك أثناء التفكير",
            )
        )
        cursor = round(cursor + step, 2)
        remaining = round(remaining - step, 2)
    scenes[first : last + 1] = rebuilt

    plan.pacing.duration_s = round(plan.pacing.duration_s + delta, 2)
    for moment in (plan.hint, plan.reveal, plan.explanation):
        if moment is not None and moment.at_s >= think_end_before - 1e-6:
            moment.at_s = round(moment.at_s + delta, 2)
    if (
        plan.extra_puzzle is not None
        and plan.extra_puzzle.starts_at_s >= think_end_before - 1e-6
    ):
        plan.extra_puzzle.starts_at_s = round(plan.extra_puzzle.starts_at_s + delta, 2)
    if plan.share_trigger.at_s >= think_end_before - 1e-6:
        plan.share_trigger.at_s = round(plan.share_trigger.at_s + delta, 2)
    plan.thinking_time.seconds = new
    actions.append(
        RepairAction(
            code="thinking_time",
            description=f"عُدّل وقت التفكير من {old:g}s إلى {new:g}s",
        )
    )


def _repair_share_copy(
    plan: EngagementPlan, cfg: EngagementConfig, actions: list[RepairAction]
) -> None:
    if word_count(plan.share_trigger.text) <= cfg.share_max_words:
        return
    candidate = next(
        (
            variant
            for variant in SHARE_VARIANTS
            if word_count(variant.text) <= cfg.share_max_words
        ),
        SHARE_VARIANTS[0],
    )
    plan.share_trigger.text = candidate.text
    plan.share_trigger.variant_id = candidate.id
    actions.append(RepairAction(code="share_copy", description="قُصّرت دعوة المشاركة"))


def _repair_comment(
    plan: EngagementPlan, cfg: EngagementConfig, actions: list[RepairAction]
) -> None:
    prompt = plan.comment_prompt
    changed = False
    if prompt.fabricated_claim or not prompt.respectful:
        prompt.fabricated_claim = False
        prompt.respectful = True
        prompt.kind = CommentKind.ANSWER
        changed = True
    if plan.extra_puzzle is not None and prompt.kind != CommentKind.EXTRA_PUZZLE_ANSWER:
        prompt.kind = CommentKind.EXTRA_PUZZLE_ANSWER
        changed = True
    if plan.extra_puzzle is None and prompt.kind == CommentKind.EXTRA_PUZZLE_ANSWER:
        prompt.kind = CommentKind.ANSWER
        changed = True
    if changed or word_count(prompt.text) > cfg.comment_max_words:
        variant = next(
            (
                item
                for item in COMMENT_VARIANTS[prompt.kind]
                if word_count(item.text) <= cfg.comment_max_words
            ),
            COMMENT_VARIANTS[prompt.kind][0],
        )
        prompt.text = variant.text
        actions.append(
            RepairAction(
                code="comment_copy", description="استُبدلت دعوة التعليق بدعوة آمنة"
            )
        )


def _repair_extra_puzzle(
    plan: EngagementPlan, cfg: EngagementConfig, actions: list[RepairAction]
) -> None:
    extra = plan.extra_puzzle
    if extra is None:
        return
    if extra.solution_revealed:
        extra.solution_revealed = False
        actions.append(
            RepairAction(code="loop_solution", description="أُخفي حل اللغز الإضافي")
        )
    if extra.hides_main_solution:
        extra.hides_main_solution = False
        actions.append(
            RepairAction(code="loop_main_solution", description="حُمي حل اللغز الرئيسي")
        )
    if not any(
        marker in normalize_for_match(extra.prompt) for marker in _COMMENT_MARKERS
    ):
        extra.prompt = "اكتب إجابتك في التعليقات"
        actions.append(
            RepairAction(
                code="loop_prompt", description="أضيف طلب الإجابة في التعليقات"
            )
        )
    if len(extra.options) > cfg.max_options:
        extra.options = extra.options[: cfg.max_options]
        actions.append(
            RepairAction(
                code="loop_options", description="قُلّص عدد خيارات اللغز الإضافي"
            )
        )


def _repair_debate(plan: EngagementPlan, actions: list[RepairAction]) -> None:
    debate = plan.debate
    if debate is None:
        return
    unfair = (
        not debate.fair
        or not debate.solvable
        or not debate.answer_verified
        or debate.misleading
        or debate.intentional_wrong_solution
        or (debate.multiple_valid_answers and len(debate.accepted_answers) < 2)
    )
    if unfair:
        plan.debate = None
        actions.append(
            RepairAction(
                code="debate_dropped", description="حُذفت التفصيلة الخادعة غير العادلة"
            )
        )


def _repair_captions(
    plan: EngagementPlan, cfg: EngagementConfig, actions: list[RepairAction]
) -> None:
    spec = plan.silent_viewing
    if not spec.has_voiceover:
        return
    if not (spec.captions_text or "").strip():
        spec.captions_text = (
            f"{plan.main_question}\n{plan.reveal.answer}\n{plan.explanation.text}"
        )
        actions.append(
            RepairAction(
                code="captions_added", description="أُضيفت ترجمة نصية للتعليق الصوتي"
            )
        )
    if not any(element.role == TextRole.CAPTION for element in spec.elements):
        spec.elements.append(
            make_text_element(
                cfg,
                TextRole.CAPTION,
                spec.captions_text or "",
                0.68,
                0.05,
                34,
            )
        )
        actions.append(
            RepairAction(code="caption_element", description="أُضيف عنصر الترجمة المرئي")
        )


def _repair_share_position(
    plan: EngagementPlan, cfg: EngagementConfig, actions: list[RepairAction]
) -> None:
    minimum = plan.reveal.at_s + cfg.share_min_gap_after_reveal_s
    if plan.share_trigger.at_s >= minimum - 1e-6:
        return
    scenes = plan.pacing.scenes
    index = next(
        (i for i, scene in enumerate(scenes) if scene.purpose == ScenePurpose.SHARE),
        None,
    )
    if index is None:
        return
    share_scene = scenes.pop(index)
    duration = round(share_scene.end_s - share_scene.start_s, 2)
    removed_start = share_scene.start_s
    for position in range(index, len(scenes)):
        scenes[position] = _shift_scene(scenes[position], -duration)
    for moment in (plan.hint, plan.reveal, plan.explanation):
        if moment is not None and moment.at_s >= removed_start - 1e-6:
            moment.at_s = round(moment.at_s - duration, 2)
    if (
        plan.extra_puzzle is not None
        and plan.extra_puzzle.starts_at_s >= removed_start - 1e-6
    ):
        plan.extra_puzzle.starts_at_s = round(
            plan.extra_puzzle.starts_at_s - duration, 2
        )
    plan.pacing.duration_s = round(plan.pacing.duration_s - duration, 2)

    end = scenes[-1].end_s if scenes else 0.0
    new_share = Scene(
        purpose=ScenePurpose.SHARE,
        start_s=end,
        end_s=round(end + duration, 2),
        adds_value=True,
        visual_change=True,
        description=share_scene.description,
    )
    scenes.append(new_share)
    plan.share_trigger.at_s = new_share.start_s
    plan.pacing.duration_s = new_share.end_s

    minimum = plan.reveal.at_s + cfg.share_min_gap_after_reveal_s
    if plan.share_trigger.at_s < minimum - 1e-6 and len(scenes) >= 2:
        needed = round(minimum - plan.share_trigger.at_s, 2)
        previous = scenes[-2]
        previous.end_s = round(previous.end_s + needed, 2)
        share_duration = new_share.end_s - new_share.start_s
        new_start = round(new_share.start_s + needed, 2)
        new_share = Scene(
            purpose=ScenePurpose.SHARE,
            start_s=new_start,
            end_s=round(new_start + share_duration, 2),
            adds_value=True,
            visual_change=True,
            description=new_share.description,
        )
        scenes[-1] = new_share
        plan.share_trigger.at_s = new_share.start_s
        plan.pacing.duration_s = new_share.end_s
    actions.append(
        RepairAction(
            code="share_position",
            description="نُقلت دعوة المشاركة إلى ما بعد كشف الحل",
        )
    )


def _repair_text_elements(
    plan: EngagementPlan, cfg: EngagementConfig, actions: list[RepairAction]
) -> None:
    spec = plan.silent_viewing
    elements = spec.elements
    changed = False

    def ensure(role: TextRole, text: str, y: float, height: float, font: int) -> None:
        nonlocal changed
        matches = [element for element in elements if element.role == role]
        if not matches:
            elements.append(make_text_element(cfg, role, text, y, height, font))
            changed = True
            return
        wrapped = wrap_text(text, cfg.max_chars_per_line)
        if matches[0].text != wrapped:
            matches[0].text = wrapped
            changed = True

    ensure(TextRole.HOOK, plan.hook.text, 0.16, 0.14, 64)
    ensure(TextRole.QUESTION, plan.main_question, 0.16, 0.18, 64)
    ensure(TextRole.TIMER, f"{plan.thinking_time.seconds:g} ثوانٍ", 0.62, 0.10, 48)
    ensure(TextRole.ANSWER, plan.reveal.text, 0.28, 0.14, 52)
    ensure(TextRole.EXPLANATION, plan.explanation.text, 0.46, 0.22, 40)
    ensure(TextRole.CTA, plan.share_trigger.text, 0.56, 0.08, 40)

    if spec.options:
        if not any(element.role == TextRole.INSTRUCTION for element in elements):
            elements.append(
                make_text_element(
                    cfg, TextRole.INSTRUCTION, "اختر الإجابة الصحيحة", 0.36, 0.07, 40
                )
            )
            changed = True
        option_texts = [
            normalize_for_match(element.text)
            for element in elements
            if element.role == TextRole.OPTION
        ]
        option_count = len(option_texts)
        for option in spec.options[: cfg.max_options]:
            if normalize_for_match(option) not in option_texts:
                elements.append(
                    make_text_element(
                        cfg,
                        TextRole.OPTION,
                        option,
                        0.44 + option_count * 0.075,
                        0.06,
                        44,
                    )
                )
                option_count += 1
                changed = True

    if plan.extra_puzzle is not None:
        extra_text = normalize_for_match(plan.extra_puzzle.text)
        if not any(
            element.role == TextRole.QUESTION
            and normalize_for_match(element.text) == extra_text
            for element in elements
        ):
            elements.append(
                make_text_element(
                    cfg, TextRole.QUESTION, plan.extra_puzzle.text, 0.34, 0.16, 52
                )
            )
            changed = True

    for element in elements:
        minimum = cfg.font_min_for_role(element.role.value)
        if element.font_px < minimum:
            element.font_px = minimum
            changed = True
        if longest_line_chars(element.text) > cfg.max_chars_per_line:
            element.text = wrap_text(element.text, cfg.max_chars_per_line)
            changed = True
        if _clamp_to_safe_zone(element, cfg):
            changed = True

    if changed:
        actions.append(
            RepairAction(code="text_elements", description="عُدّلت أحجام النص ومواضعه")
        )


def _clamp_to_safe_zone(element: TextElement, cfg: EngagementConfig) -> bool:
    left = cfg.safe_side_pct
    right = 1 - cfg.safe_side_pct
    top = cfg.safe_top_pct
    bottom = 1 - cfg.safe_bottom_pct
    width = min(element.width, right - left)
    height = min(element.height, bottom - top)
    x = min(max(element.x, left), right - width)
    y = min(max(element.y, top), bottom - height)
    if (
        abs(width - element.width) < 1e-6
        and abs(height - element.height) < 1e-6
        and abs(x - element.x) < 1e-6
        and abs(y - element.y) < 1e-6
    ):
        return False
    element.width = round(width, 4)
    element.height = round(height, 4)
    element.x = round(x, 4)
    element.y = round(y, 4)
    return True


def _close_pacing_gaps(plan: EngagementPlan, actions: list[RepairAction]) -> None:
    scenes = plan.pacing.scenes
    fixed = False
    for index in range(1, len(scenes)):
        gap = round(scenes[index].start_s - scenes[index - 1].end_s, 4)
        if abs(gap) < 1e-6:
            continue
        delta = -gap
        for position in range(index, len(scenes)):
            scenes[position] = _shift_scene(scenes[position], delta)
        plan.pacing.duration_s = round(plan.pacing.duration_s + delta, 2)
        fixed = True
    if fixed:
        actions.append(
            RepairAction(
                code="pacing_gaps", description="أُغلقت الفترات الفارغة بين المشاهد"
            )
        )


def _resync_moments(plan: EngagementPlan) -> None:
    by_purpose = {scene.purpose: scene for scene in plan.pacing.scenes}
    if ScenePurpose.REVEAL in by_purpose:
        plan.reveal.at_s = by_purpose[ScenePurpose.REVEAL].start_s
    if ScenePurpose.EXPLANATION in by_purpose:
        plan.explanation.at_s = by_purpose[ScenePurpose.EXPLANATION].start_s
    if ScenePurpose.HINT in by_purpose and plan.hint is not None:
        plan.hint.at_s = by_purpose[ScenePurpose.HINT].start_s
    if ScenePurpose.EXTRA_PUZZLE in by_purpose and plan.extra_puzzle is not None:
        plan.extra_puzzle.starts_at_s = by_purpose[ScenePurpose.EXTRA_PUZZLE].start_s
    if ScenePurpose.SHARE in by_purpose:
        plan.share_trigger.at_s = by_purpose[ScenePurpose.SHARE].start_s


def _shift_scene(scene: Scene, delta: float) -> Scene:
    duration = scene.end_s - scene.start_s
    start = round(scene.start_s + delta, 2)
    return Scene(
        purpose=scene.purpose,
        start_s=start,
        end_s=round(start + duration, 2),
        adds_value=scene.adds_value,
        visual_change=scene.visual_change,
        description=scene.description,
    )
