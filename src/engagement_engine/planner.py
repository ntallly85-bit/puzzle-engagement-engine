"""Engagement planner: turns a verified puzzle into a paced interaction plan."""

from __future__ import annotations

from uuid import uuid4

from .config import EngagementConfig
from .copy_library import (
    CommentLibrary,
    HookLibrary,
    HookTemplate,
    ShareTriggerLibrary,
    choose_rotating,
    validate_hook_proposal,
)
from .errors import EngagementEngineError, UnverifiedPuzzleError
from .integrations.protocols import HookIntelligenceEngine
from .memory import ChannelMemory, NullChannelMemory
from .models import (
    CommentKind,
    CommentPrompt,
    DebateTrigger,
    EngagementPlan,
    ExplanationMoment,
    ExtraPuzzle,
    HintMoment,
    Hook,
    PacingPlan,
    PlannerOptions,
    Presentation,
    PuzzleBrief,
    RevealMoment,
    Scene,
    ScenePurpose,
    ShareTrigger,
    SilentViewingSpec,
    TextElement,
    TextRole,
    ThinkingTime,
)
from .text import starts_with_banned_opening, word_count, wrap_text

_WHITE = "#FFFFFF"
_BACKGROUND = "#0B1020"
_ACCENT = "#FDE047"


class _Timeline:
    def __init__(self) -> None:
        self.t = 0.0
        self.scenes: list[Scene] = []

    def add(
        self,
        purpose: ScenePurpose,
        duration: float,
        description: str,
        visual_change: bool = True,
    ) -> tuple[float, float]:
        duration = max(0.05, round(duration, 2))
        start = round(self.t, 2)
        end = round(start + duration, 2)
        self.scenes.append(
            Scene(
                purpose=purpose,
                start_s=start,
                end_s=end,
                adds_value=True,
                visual_change=visual_change,
                description=description,
            )
        )
        self.t = end
        return start, end


class EngagementPlanner:
    """Builds a complete engagement plan before any video is rendered."""

    def __init__(
        self,
        config: EngagementConfig | None = None,
        memory: ChannelMemory | None = None,
        share_library: ShareTriggerLibrary | None = None,
        comment_library: CommentLibrary | None = None,
        hook_library: HookLibrary | None = None,
        hook_engine: HookIntelligenceEngine | None = None,
        id_factory=None,
    ) -> None:
        self.config = config or EngagementConfig()
        self.memory = memory or NullChannelMemory()
        self.share_library = share_library or ShareTriggerLibrary()
        self.comment_library = comment_library or CommentLibrary()
        self.hook_library = hook_library or HookLibrary()
        self.hook_engine = hook_engine
        self._id_factory = id_factory or (lambda: uuid4().hex)

    def plan(
        self, puzzle: PuzzleBrief, options: PlannerOptions | None = None
    ) -> EngagementPlan:
        if not puzzle.solution_verified:
            raise UnverifiedPuzzleError(puzzle.puzzle_id, "solution_verified is false")
        options = options or PlannerOptions()
        cfg = self.config
        warnings: list[str] = []

        hook = self._hook(puzzle, warnings)
        thinking = self._thinking_time(puzzle, options)

        include_extra = options.include_extra_puzzle
        if include_extra is None:
            include_extra = puzzle.extra_puzzle is not None and puzzle.difficulty >= 3
        if include_extra and puzzle.extra_puzzle is None:
            warnings.append("extra_puzzle_requested_but_missing")
            include_extra = False
        if (
            include_extra
            and puzzle.extra_puzzle is not None
            and not puzzle.extra_puzzle.verified
        ):
            warnings.append("extra_puzzle_skipped_unverified")
            include_extra = False

        debate = self._debate(puzzle, options, warnings)

        hint_text = self._hint_text(puzzle, options)
        question_duration = _reading_duration(puzzle.question, 2.0, 4.0)
        explanation_duration = _reading_duration(puzzle.explanation, 2.2, 5.0)

        timeline = _Timeline()
        timeline.add(ScenePurpose.HOOK, 1.8, "لقطة خطاف فورية مع تكبير وضربة صوتية")
        timeline.add(
            ScenePurpose.QUESTION, question_duration, "تكبير على السؤال والخيارات"
        )
        remaining = thinking.seconds
        while remaining > 1e-6:
            step = min(1.0, round(remaining, 2))
            timeline.add(
                ScenePurpose.THINK,
                step,
                "عداد دائري متحرك أثناء التفكير",
            )
            remaining = round(remaining - step, 2)
        hint_start: float | None = None
        if hint_text is not None:
            hint_start, _ = timeline.add(
                ScenePurpose.HINT, 1.2, "إبراز تفصيلة صغيرة كتلميح"
            )
        reveal_start, _ = timeline.add(ScenePurpose.REVEAL, 1.8, "كشف الإجابة مع تكبير")
        explanation_start, _ = timeline.add(
            ScenePurpose.EXPLANATION, explanation_duration, "شرح بصري مختصر"
        )
        extra_start: float | None = None
        if include_extra:
            extra_start, _ = timeline.add(
                ScenePurpose.EXTRA_PUZZLE, 3.8, "لغز إضافي مفتوح في نهاية الفيديو"
            )
        timeline.add(ScenePurpose.COMMENT, 1.6, "دعوة محددة للتعليق")
        share_start, _ = timeline.add(ScenePurpose.SHARE, 1.8, "دعوة طبيعية للمشاركة")

        reveal_text = f"الإجابة: {puzzle.answer}"
        if puzzle.has_multiple_valid_answers:
            reveal_text = f"الإجابة: {puzzle.answer} — وهناك إجابات أخرى صحيحة"

        comment_kind = self._comment_kind(puzzle, include_extra)
        comment_variant = self.comment_library.choose(
            comment_kind,
            self.memory.recent_comment_phrases(
                puzzle.channel_id, limit=cfg.recent_phrase_window
            ),
        )
        share_variant = self.share_library.choose(
            self.memory.recent_share_phrases(
                puzzle.channel_id, limit=cfg.recent_phrase_window
            ),
            variant_id=options.share_variant_id,
        )

        extra_puzzle = None
        if (
            include_extra
            and puzzle.extra_puzzle is not None
            and extra_start is not None
        ):
            extra_puzzle = ExtraPuzzle(
                text=puzzle.extra_puzzle.text,
                options=puzzle.extra_puzzle.options,
                prompt="اكتب إجابتك في التعليقات",
                loop_motif=_loop_motif(hook),
                transition="match_cut_to_opening_frame",
                starts_at_s=extra_start,
                solution_revealed=False,
                hides_main_solution=False,
            )

        has_voiceover = options.voiceover or puzzle.voiceover_text is not None
        captions_text = None
        if has_voiceover:
            captions_text = puzzle.voiceover_text or (
                f"{puzzle.question}\n{puzzle.answer}\n{puzzle.explanation}"
            )

        silent_viewing = self._silent_viewing(
            puzzle,
            hook_text=hook.text,
            reveal_text=reveal_text,
            share_text=share_variant.text,
            extra=extra_puzzle,
            has_voiceover=has_voiceover,
            captions_text=captions_text,
        )

        plan = EngagementPlan(
            plan_id=self._id_factory(),
            puzzle_id=puzzle.puzzle_id,
            channel_id=puzzle.channel_id,
            puzzle_type=puzzle.puzzle_type,
            difficulty=puzzle.difficulty,
            hook=hook,
            main_question=puzzle.question,
            presentation=self._presentation(puzzle, thinking.seconds),
            thinking_time=thinking,
            hint=(
                HintMoment(at_s=hint_start, text=hint_text)
                if hint_text is not None and hint_start is not None
                else None
            ),
            reveal=RevealMoment(
                at_s=reveal_start,
                text=reveal_text,
                answer=puzzle.answer,
                acknowledges_multiple_answers=puzzle.has_multiple_valid_answers,
                clear=True,
            ),
            explanation=ExplanationMoment(
                at_s=explanation_start, text=puzzle.explanation
            ),
            silent_viewing=silent_viewing,
            comment_prompt=CommentPrompt(text=comment_variant.text, kind=comment_kind),
            share_trigger=ShareTrigger(
                text=share_variant.text, variant_id=share_variant.id, at_s=share_start
            ),
            extra_puzzle=extra_puzzle,
            debate=debate,
            pacing=PacingPlan(duration_s=timeline.t, scenes=timeline.scenes),
            solution_verified=puzzle.solution_verified,
            multiple_valid_answers=puzzle.has_multiple_valid_answers,
            accepted_answers=puzzle.accepted_answers,
            metadata={
                "hook_style": hook.style,
                "ending_type": "smart_loop" if extra_puzzle else "solution_only",
                "voiceover": has_voiceover,
                "share_variant_id": share_variant.id,
                "comment_kind": comment_kind.value,
                "puzzle_type": puzzle.puzzle_type,
                "difficulty": puzzle.difficulty,
                "hint_included": hint_text is not None,
                "debate_included": debate is not None,
                "warnings": warnings,
            },
        )
        return plan

    def _hook(self, puzzle: PuzzleBrief, warnings: list[str]) -> Hook:
        cfg = self.config
        if self.hook_engine is not None:
            for proposal in self.hook_engine.propose_hooks(puzzle, limit=5):
                proposal = validate_hook_proposal(proposal)
                if word_count(proposal.text) > cfg.hook_max_words:
                    continue
                if starts_with_banned_opening(proposal.text, cfg.banned_openings):
                    continue
                return Hook(
                    text=proposal.text,
                    visual_action=proposal.visual_action,
                    sound_effect=proposal.sound_effect,
                    style=proposal.style,
                    starts_at_ms=0,
                    challenge_visible_by_ms=150,
                )
        if puzzle.suggested_hook is not None:
            proposal = puzzle.suggested_hook.strip()
            banned = starts_with_banned_opening(proposal, cfg.banned_openings)
            if banned:
                warnings.append(f"suggested_hook_rejected_greeting:{banned}")
            elif word_count(proposal) > cfg.hook_max_words:
                warnings.append("suggested_hook_rejected_too_long")
            else:
                return Hook(
                    text=proposal,
                    visual_action="sudden_zoom",
                    sound_effect="whoosh",
                    style="author_hint",
                    starts_at_ms=0,
                    challenge_visible_by_ms=150,
                )

        candidates = [
            template
            for template in self.hook_library.candidates(puzzle)
            if word_count(template.text) <= cfg.hook_max_words
            and starts_with_banned_opening(template.text, cfg.banned_openings) is None
        ]
        if not candidates:
            raise EngagementEngineError(
                "no hook template satisfies the hook constraints"
            )
        recent = self.memory.recent_hook_texts(
            puzzle.channel_id, limit=cfg.recent_phrase_window
        )
        chosen = self._choose_hook_template(candidates, recent)
        return Hook(
            text=chosen.text,
            visual_action=chosen.visual_action,
            sound_effect=chosen.sound_effect,
            style=chosen.style,
            starts_at_ms=0,
            challenge_visible_by_ms=150,
        )

    def _choose_hook_template(
        self, candidates: list[HookTemplate], recent: list[str]
    ) -> HookTemplate:
        from .copy_library import CopyVariant

        variants = tuple(
            CopyVariant(f"candidate_{index}", template.text)
            for index, template in enumerate(candidates)
        )
        chosen = choose_rotating(variants, recent)
        return candidates[int(chosen.id.removeprefix("candidate_"))]

    def _thinking_time(
        self, puzzle: PuzzleBrief, options: PlannerOptions
    ) -> ThinkingTime:
        cfg = self.config
        seconds = cfg.thinking_time_by_difficulty[puzzle.difficulty]
        if options.thinking_time_override is not None:
            seconds = options.thinking_time_override
        seconds = round(min(cfg.thinking_max_s, max(cfg.thinking_min_s, seconds)), 1)
        prompt = "أوقف الفيديو وفكر قليلاً" if puzzle.difficulty >= 4 else None
        return ThinkingTime(
            seconds=seconds,
            counter_style="ring",
            tick_sound=True,
            prompt_text=prompt,
        )

    def _hint_text(self, puzzle: PuzzleBrief, options: PlannerOptions) -> str | None:
        include_hint = options.include_hint
        if include_hint is None:
            include_hint = puzzle.difficulty >= 4
        if not include_hint:
            return None
        if puzzle.visual_clues:
            return puzzle.visual_clues[0]
        return "ركّز على التفصيلة الصغيرة"

    def _debate(
        self,
        puzzle: PuzzleBrief,
        options: PlannerOptions,
        warnings: list[str],
    ) -> DebateTrigger | None:
        brief = puzzle.debate
        if brief is None:
            return None
        include = options.include_debate
        if include is None:
            include = puzzle.difficulty >= 3
        if not include:
            return None
        unfair_reasons = []
        if not brief.fair:
            unfair_reasons.append("fair=false")
        if not brief.solvable:
            unfair_reasons.append("solvable=false")
        if not brief.answer_verified:
            unfair_reasons.append("answer_verified=false")
        if brief.misleading:
            unfair_reasons.append("misleading=true")
        if brief.intentional_wrong_solution:
            unfair_reasons.append("intentional_wrong_solution=true")
        if unfair_reasons:
            warnings.append("debate_dropped_unfair:" + ",".join(unfair_reasons))
            return None
        if brief.multiple_valid_answers and len(brief.accepted_answers) < 2:
            warnings.append("debate_dropped_unfair:multiple_answers_not_acknowledged")
            return None
        return DebateTrigger(**brief.model_dump())

    def _comment_kind(self, puzzle: PuzzleBrief, include_extra: bool) -> CommentKind:
        if include_extra:
            return CommentKind.EXTRA_PUZZLE_ANSWER
        if puzzle.has_multiple_valid_answers or puzzle.difficulty >= 4:
            return CommentKind.DISCUSSION
        if puzzle.difficulty <= 2:
            return CommentKind.SECONDS_TO_SOLVE
        return CommentKind.ANSWER

    def _presentation(
        self, puzzle: PuzzleBrief, thinking_seconds: float
    ) -> Presentation:
        focus_changes = ["zoom_on_question", f"countdown_{thinking_seconds:g}s"]
        if puzzle.options:
            focus_changes.append("highlight_options")
        if puzzle.visual_clues:
            focus_changes.append("slow_zoom_on_clue")
        focus_changes.append("reveal_zoom")
        return Presentation(
            layout="question_top_options_center" if puzzle.options else "image_focus",
            options_visible=bool(puzzle.options),
            focus_changes=focus_changes,
            notes="كل مرحلة لها تركيز بصري مختلف لمنع الجمود",
        )

    def _silent_viewing(
        self,
        puzzle: PuzzleBrief,
        *,
        hook_text: str,
        reveal_text: str,
        share_text: str,
        extra: ExtraPuzzle | None,
        has_voiceover: bool,
        captions_text: str | None,
    ) -> SilentViewingSpec:
        cfg = self.config
        elements: list[TextElement] = [
            make_text_element(cfg, TextRole.HOOK, hook_text, 0.16, 0.14, 64),
            make_text_element(cfg, TextRole.QUESTION, puzzle.question, 0.16, 0.18, 64),
            make_text_element(
                cfg, TextRole.TIMER, "٣ ثوانٍ", 0.62, 0.10, 48, foreground=_ACCENT
            ),
            make_text_element(
                cfg, TextRole.ANSWER, reveal_text, 0.28, 0.14, 52, foreground=_ACCENT
            ),
            make_text_element(
                cfg, TextRole.EXPLANATION, puzzle.explanation, 0.46, 0.22, 40
            ),
            make_text_element(cfg, TextRole.CTA, share_text, 0.56, 0.08, 40),
        ]
        if puzzle.options:
            elements.append(
                make_text_element(
                    cfg, TextRole.INSTRUCTION, "اختر الإجابة الصحيحة", 0.36, 0.07, 40
                )
            )
            for index, option in enumerate(puzzle.options[: cfg.max_options]):
                elements.append(
                    make_text_element(
                        cfg,
                        TextRole.OPTION,
                        option,
                        0.44 + index * 0.075,
                        0.06,
                        44,
                    )
                )
        if extra is not None:
            elements.append(
                make_text_element(cfg, TextRole.QUESTION, extra.text, 0.34, 0.16, 52)
            )
            elements.append(
                make_text_element(
                    cfg, TextRole.CTA, extra.prompt, 0.56, 0.08, 40, foreground=_ACCENT
                )
            )
        if has_voiceover and captions_text:
            elements.append(
                make_text_element(cfg, TextRole.CAPTION, captions_text, 0.68, 0.05, 34)
            )
        return SilentViewingSpec(
            question_text=puzzle.question,
            options=puzzle.options,
            timer_visual=True,
            answer_text=reveal_text,
            explanation_text=puzzle.explanation,
            has_voiceover=has_voiceover,
            captions_text=captions_text,
            elements=elements,
        )


def make_text_element(
    cfg: EngagementConfig,
    role: TextRole,
    text: str,
    y: float,
    height: float,
    font_px: int,
    *,
    foreground: str = _WHITE,
    background: str = _BACKGROUND,
) -> TextElement:
    return TextElement(
        role=role,
        text=wrap_text(text, cfg.max_chars_per_line),
        font_px=max(font_px, cfg.font_min_for_role(role.value)),
        foreground_hex=foreground,
        background_hex=background,
        x=cfg.safe_side_pct,
        y=y,
        width=1 - 2 * cfg.safe_side_pct,
        height=height,
    )


def _reading_duration(text: str, minimum: float, maximum: float) -> float:
    return round(max(minimum, min(maximum, word_count(text) / 2.2)), 2)


def _loop_motif(hook: Hook) -> str:
    return f"{hook.visual_action}_match"
