"""数据集上传、字段映射与入库路由（L4 只做参数校验与委托，不含 SQL 与业务逻辑）。"""

from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.ingest.service import (
    commit_dataset_conversations,
    confirm_mapping_and_preview,
    get_mapping_suggestion,
    list_all_datasets,
    preview_dataset_redaction,
    upload_dataset_file,
)
from app.schemas.datasets import (
    DatasetCommitRequest,
    DatasetCommitResponse,
    DatasetListResponse,
    DatasetUploadResponse,
    MappingConfirmRequest,
    MappingConfirmResponse,
    MappingSuggestResponse,
)
from app.schemas.privacy import RedactionPreviewRequest, RedactionPreviewResponse

router = APIRouter(prefix="/datasets", tags=["datasets"])


@router.get("", response_model=DatasetListResponse)
def list_datasets_endpoint(db: Annotated[Session, Depends(get_db)]) -> DatasetListResponse:
    """获取数据集资产列表。"""
    return list_all_datasets(db)


@router.post("", response_model=DatasetUploadResponse, status_code=201)
def upload_dataset_endpoint(
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File(...)],
) -> DatasetUploadResponse:
    """上传 JSON / JSONL / CSV 日志文件（≤200MB）并自动探测结构。"""
    return upload_dataset_file(db, file)


@router.get("/{dataset_id}/mapping/suggest", response_model=MappingSuggestResponse)
def suggest_mapping_endpoint(
    dataset_id: str,
    db: Annotated[Session, Depends(get_db)],
) -> MappingSuggestResponse:
    """获取自动字段映射建议与前 3 条原始样本。"""
    return get_mapping_suggestion(db, dataset_id)


@router.post("/{dataset_id}/mapping", response_model=MappingConfirmResponse)
def confirm_mapping_endpoint(
    dataset_id: str,
    payload: MappingConfirmRequest,
    db: Annotated[Session, Depends(get_db)],
) -> MappingConfirmResponse:
    """确认或手改字段映射，返回前 5 条会话渲染预览与坏行统计。"""
    return confirm_mapping_and_preview(db, dataset_id, payload)


@router.post("/{dataset_id}/redaction/preview", response_model=RedactionPreviewResponse)
def preview_redaction_endpoint(
    dataset_id: str,
    payload: RedactionPreviewRequest,
    db: Annotated[Session, Depends(get_db)],
) -> RedactionPreviewResponse:
    """基于上传文件流实时预览脱敏前后对照与命中统计（原文不落库）。"""
    return preview_dataset_redaction(db, dataset_id, payload)


@router.post("/{dataset_id}/commit", response_model=DatasetCommitResponse)
def commit_dataset_endpoint(
    dataset_id: str,
    payload: DatasetCommitRequest,
    db: Annotated[Session, Depends(get_db)],
) -> DatasetCommitResponse:
    """按全量或随机采样策略将解析后的会话批量写入数据库。"""
    return commit_dataset_conversations(db, dataset_id, payload)
