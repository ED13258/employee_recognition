from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from model.judge import Judge
from model.meeting import Meeting
from model.nominate import Nominate
from model.prize import Prize
from model.vote import Vote


def passes_threshold(pass_count: int, proportion: float, judge_count: int) -> int:
    """
    門檻判斷：通過票數 >= 門檻比例 × 評審人數 時為 1（通過），否則為 0。
    送出選票與修改門檻比例（TPR4）共用，規則不會不一致。
    用 Decimal 計算，避免 0.7 × 10 = 7.000000000000001 之類的浮點誤差。
    """
    required = Decimal(str(proportion)) * judge_count
    return 1 if Decimal(pass_count) >= required else 0


async def recalculate_meeting_thresholds(session: AsyncSession, meeting: Meeting, cur: int) -> int:
    """
    TPR4：依會議目前的門檻比例，重新計算會議中所有已有選票的提名的門檻結果。
    尚無選票的提名維持空值（TPR5）。只修改 threshold 與 updated_at，不 commit，由呼叫端決定交易範圍。
    回傳重新計算的提名數量。
    """
    judge_count = (await session.execute(
        select(func.count(Judge.id)).where(Judge.meeting_id == meeting.id)
    )).scalar_one()

    pass_counts = (await session.execute(
        select(Vote.nominate_id, func.sum(Vote.pass_))
        .join(Nominate, Nominate.id == Vote.nominate_id)
        .join(Prize, Prize.id == Nominate.prize_id)
        .where(Prize.meeting_id == meeting.id)
        .group_by(Vote.nominate_id)
    )).all()
    if not pass_counts:
        return 0

    counts = {nominate_id: int(total) for nominate_id, total in pass_counts}
    nominations = (await session.execute(
        select(Nominate).where(Nominate.id.in_(counts))
    )).scalars().all()
    for nomination in nominations:
        nomination.threshold = passes_threshold(counts[nomination.id], meeting.proportion, judge_count)
        nomination.updated_at = cur
    await session.flush()
    return len(nominations)
