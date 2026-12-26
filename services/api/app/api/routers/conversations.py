"""单条会话原文与证据偏移详情接口（L4 只做参数绑定与委托 query 层）。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.query.conversations import get_conversation_detail, search_conversations
from app.schemas.insights import ConversationDetailResponse, ConversationSearchResponse

router = APIRouter(prefix="/conversations", tags=["conversations"])
DbSession = Annotated[Session, Depends(get_db)]


@router.get("/search", response_model=ConversationSearchResponse)
def search_conversations_endpoint(
    db: DbSession,
    q: str = Query(default="", max_length=80),
    job_id: str | None = Query(default=None),
    limit: int = Query(default=5, ge=1, le=10),
) -> ConversationSearchResponse:
    """按会话 ID / source_id / 摘要关键字检索脱敏会话（支撑 ⌘K 命令面板）。"""
    return search_conversations(db, q, job_id=job_id, limit=limit)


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
