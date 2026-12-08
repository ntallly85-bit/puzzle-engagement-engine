"""Arabic copy variants with rotation to avoid repeating the same CTA."""

from __future__ import annotations

from dataclasses import dataclass

from .errors import UnknownShareVariantError
from .models import CommentKind, HookProposal, PuzzleBrief
from .text import normalize_for_match


@dataclass(frozen=True)
class CopyVariant:
    id: str
    text: str


SHARE_VARIANTS: tuple[CopyVariant, ...] = (
    CopyVariant("friend_smart", "أرسل هذا اللغز لصديقك الذكي وشوف هل يقدر يحله"),
    CopyVariant("test_friends", "اختبر ذكاء أصحابك بهذا التحدي"),
    CopyVariant("first_person", "من أول شخص تعرفه يستطيع حل هذا اللغز؟"),
    CopyVariant("believer", "شارك الفيديو مع شخص تعتقد أنه سيكتشف الإجابة"),
    CopyVariant("fastest", "تحدَّ صديقك: من يحل أسرع؟"),
    CopyVariant("genius", "أرسله لشخص يظن نفسه عبقرياً"),
    CopyVariant("smarter", "هل لديك صديق أذكى منك؟ جرّبه بهذا اللغز"),
    CopyVariant("team", "شارك اللغز مع فريقك وشوف من يكتشفها أولاً"),
    CopyVariant("one_friend", "أرسله لصديق واحد فقط… هل ينجح؟"),
    CopyVariant("challenge", "تحدَّ من تعرفه: هل يجد الحل قبل نهاية الفيديو؟"),
)

COMMENT_VARIANTS: dict[CommentKind, tuple[CopyVariant, ...]] = {
    CommentKind.ANSWER: (
        CopyVariant("answer_now", "ما إجابتك؟ اكتبها قبل أن ترى الحل"),
        CopyVariant("answer_yours", "إجابتك؟ اكتبها الآن"),
        CopyVariant("answer_think", "ما الحل برأيك؟ اكتبه في التعليقات"),
    ),
    CommentKind.SECONDS_TO_SOLVE: (
        CopyVariant("seconds_number", "كم ثانية احتجت للحل؟ اكتب الرقم"),
        CopyVariant("seconds_yours", "حدد وقتك: كم ثانية احتجت؟"),
        CopyVariant("seconds_fast", "هل حللته في أقل من ٥ ثوانٍ؟ اكتب وقتك"),
    ),
    CommentKind.DISCUSSION: (
        CopyVariant("discuss_method", "هل وجدت طريقة أخرى للحل؟ شاركها"),
        CopyVariant("discuss_steps", "ما خطواتك للحل؟ ناقشنا في التعليقات"),
        CopyVariant("discuss_other", "هل هناك إجابة أخرى صحيحة؟ اكتبها"),
    ),
    CommentKind.EXTRA_PUZZLE_ANSWER: (
        CopyVariant("extra_answer", "اكتب إجابة اللغز الإضافي في التعليقات"),
        CopyVariant("extra_last", "ما إجابة اللغز الأخير؟ اكتبها"),
        CopyVariant("extra_solve", "حل اللغز الإضافي واكتب إجابتك"),
    ),
}


@dataclass(frozen=True)
class HookTemplate:
    text: str
    style: str
    visual_action: str
    sound_effect: str
    puzzle_types: tuple[str, ...] = ()


GENERIC_HOOKS: tuple[HookTemplate, ...] = (
    HookTemplate(
        "٩٩٪ يخطئون… هل أنت منهم؟", "percent_challenge", "sudden_zoom", "impact"
    ),
    HookTemplate(
        "لديك ٥ ثوانٍ فقط… هل تستطيع؟", "timer_challenge", "countdown_pop", "click"
    ),
    HookTemplate("انظر جيداً… التفصيلة تخدعك", "detail_tease", "slow_zoom", "whoosh"),
    HookTemplate(
        "شيء واحد هنا لا مكان له… هل تراه؟", "odd_hint", "partial_reveal", "impact"
    ),
    HookTemplate(
        "لا تنخدع بالشكل… ابحث بدقة",
        "misdirection_warning",
        "whip_transition",
        "whoosh",
    ),
)

HOOKS_BY_TYPE: dict[str, tuple[HookTemplate, ...]] = {
    "odd_one_out": (
        HookTemplate(
            "واحد فقط مختلف… هل تجده؟", "odd_hint", "partial_reveal", "impact"
        ),
        HookTemplate(
            "أربعة متشابهون وواحد غريب… أين هو؟", "odd_hint", "sudden_zoom", "click"
        ),
    ),
    "hidden_number": (
        HookTemplate(
            "رقم مخفي بين الأرقام… هل تراه؟", "hidden_object", "slow_zoom", "whoosh"
        ),
        HookTemplate(
            "ابحث عن الرقم المخفي… الوقت يمضي", "hidden_object", "fast_pan", "tick"
        ),
    ),
    "pattern": (
        HookTemplate(
            "النمط مكسور… هل تكتشف القاعدة؟", "pattern_break", "glitch_reveal", "impact"
        ),
        HookTemplate(
            "سلسلة واحدة لا تكتمل… لماذا؟", "pattern_break", "sequence_scan", "click"
        ),
    ),
    "logic": (
        HookTemplate(
            "جملة واحدة تكشف الحل… هل تستطيع؟", "logic_hook", "text_pop", "click"
        ),
        HookTemplate(
            "المنطق يقول شيئاً… هل تسمعه؟", "logic_hook", "sudden_zoom", "whoosh"
        ),
    ),
    "visual_count": (
        HookTemplate("عدّ بسرعة… كم واحداً ترى؟", "count_hook", "fast_pan", "tick"),
        HookTemplate(
            "لا تعِد مرتين… كم العدد الحقيقي؟", "count_hook", "slow_zoom", "click"
        ),
    ),
    "sequence": (
        HookTemplate(
            "سلسلة واحدة مفقودة… هل تعرفها؟", "sequence_hook", "sequence_scan", "whoosh"
        ),
        HookTemplate(
            "أكمل النمط قبل نهاية العد", "sequence_hook", "countdown_pop", "tick"
        ),
    ),
    "riddle": (
        HookTemplate(
            "اللغز أسهل مما تظن… هل تحله؟", "riddle_hook", "text_pop", "click"
        ),
        HookTemplate(
            "كلمة واحدة تفصل بينك وبين الحل", "riddle_hook", "sudden_zoom", "impact"
        ),
    ),
}

ALLOWED_VISUALS = {
    "sudden_zoom",
    "slow_zoom",
    "fast_pan",
    "partial_reveal",
    "whip_transition",
    "object_drop",
    "glitch_reveal",
    "text_pop",
    "countdown_pop",
    "sequence_scan",
}

ALLOWED_SOUNDS = {"click", "whoosh", "impact", "riser", "tick"}


class ShareTriggerLibrary:
    def __init__(self, variants: tuple[CopyVariant, ...] = SHARE_VARIANTS) -> None:
        self.variants = variants

    def choose(self, recent: list[str], variant_id: str | None = None) -> CopyVariant:
        if variant_id is not None:
            for variant in self.variants:
                if variant.id == variant_id:
                    return variant
            raise UnknownShareVariantError(f"unknown share variant id: {variant_id}")
        return choose_rotating(self.variants, recent)


class CommentLibrary:
    def __init__(
        self, variants: dict[CommentKind, tuple[CopyVariant, ...]] = COMMENT_VARIANTS
    ) -> None:
        self.variants = variants

    def choose(self, kind: CommentKind, recent: list[str]) -> CopyVariant:
        return choose_rotating(self.variants[kind], recent)


class HookLibrary:
    def __init__(
        self,
        generic: tuple[HookTemplate, ...] = GENERIC_HOOKS,
        by_type: dict[str, tuple[HookTemplate, ...]] = HOOKS_BY_TYPE,
    ) -> None:
        self.generic = generic
        self.by_type = by_type

    def candidates(self, puzzle: PuzzleBrief) -> list[HookTemplate]:
        typed = list(self.by_type.get(puzzle.puzzle_type, ()))
        return [*typed, *self.generic]

    def choose(self, puzzle: PuzzleBrief, recent: list[str]) -> HookTemplate:
        candidates = self.candidates(puzzle)
        variants = tuple(
            CopyVariant(f"hook_{index}", template.text)
            for index, template in enumerate(candidates)
        )
        chosen = choose_rotating(variants, recent)
        return candidates[int(chosen.id.removeprefix("hook_"))]


def validate_hook_proposal(proposal: HookProposal) -> HookProposal:
    """Reject unknown motion/sound tokens before they reach the video engine."""
    visual = (
        proposal.visual_action
        if proposal.visual_action in ALLOWED_VISUALS
        else "sudden_zoom"
    )
    sound = (
        proposal.sound_effect if proposal.sound_effect in ALLOWED_SOUNDS else "whoosh"
    )
    return HookProposal(
        text=proposal.text,
        style=proposal.style,
        visual_action=visual,
        sound_effect=sound,
    )


def choose_rotating(
    variants: tuple[CopyVariant, ...], recent: list[str]
) -> CopyVariant:
    normalized_recent = [normalize_for_match(text) for text in recent]
    for variant in variants:
        if normalize_for_match(variant.text) not in normalized_recent:
            return variant
    # Every variant was used recently: reuse the one used longest ago.
    oldest = variants[0]
    oldest_index = -1
    for variant in variants:
        normalized = normalize_for_match(variant.text)
        index = (
            normalized_recent.index(normalized)
            if normalized in normalized_recent
            else 10**9
        )
        if index > oldest_index:
            oldest, oldest_index = variant, index
    return oldest
