"""Sample puzzle used by the demo command and by documentation."""

from __future__ import annotations

from .models import DebateBrief, ExtraPuzzleBrief, PuzzleBrief

SAMPLE_PUZZLE = PuzzleBrief(
    puzzle_id="odd-001",
    channel_id="demo-channel",
    question="أي رقم لا ينتمي إلى المجموعة: ٢، ٤، ٦، ٩، ١٠؟",
    answer="٩",
    accepted_answers=["٩", "9"],
    difficulty=3,
    puzzle_type="odd_one_out",
    options=["٢", "٤", "٩", "١٠"],
    explanation="كل الأرقام زوجية ما عدا ٩ فهو الرقم الفردي الوحيد.",
    visual_clues=["هل كل الأرقام زوجية؟", "ابحث عن الرقم الفردي"],
    solution_verified=True,
    has_multiple_valid_answers=False,
    voiceover_text="أي رقم لا ينتمي؟ كل الأرقام زوجية ما عدا واحداً.",
    extra_puzzle=ExtraPuzzleBrief(
        text="قبل أن تغادر… أي رقم مختلف: ٣، ٥، ٧، ١٠؟",
        options=["٣", "٥", "٧", "١٠"],
        answer="١٠",
        accepted_answers=["١٠", "10"],
        verified=True,
    ),
    debate=DebateBrief(
        description="الرقم ٩ يبدو زوجياً عند قراءته بسرعة لكنه فردي.",
        fair=True,
        solvable=True,
        answer_verified=True,
    ),
)
