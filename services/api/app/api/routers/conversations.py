"""单条会话原文与证据偏移详情接口（L4 只做参数绑定与委托 query 层）。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.query.conversations import get_conversation_detail
from app.schemas.insights import ConversationDetailResponse

router = APIRouter(prefix="/conversations", tags=["conversations"])
DbSession = Annotated[Session, Depends(get_db)]


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation(
    conversation_id: str,
    db: DbSession,
    job_id: str | None = Query(default=None),
    cluster_id: str | None = Query(default=None),
) -> ConversationDetailResponse:
    """获取单条会话脱敏正文、打标标签、evidence 偏移区间及同簇上下条导航。"""
    return get_conversation_detail(
        db,
        conversation_id,
        job_id=job_id,
        cluster_id=cluster_id,
    )
