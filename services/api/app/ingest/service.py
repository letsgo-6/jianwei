"""数据集导入与映射业务编排服务。"""

import uuid
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.ingest.detectors import detect_schema
from app.ingest.mapping import (
    IngestStats,
    MessageTransformer,
    iter_parsed_conversations,
    reservoir_sample,
    to_preview_conversation,
)
from app.ingest.reader import (
    FileSourceAdapter,
    detect_source_format_by_name,
    save_upload_stream,
)
from app.ingest.repository import (
    bulk_commit_conversations,
    count_committed_conversations_by_dataset,
    create_dataset_record,
    get_dataset,
    list_datasets,
    replace_redaction_stats,
    update_dataset_mapping,
)
from app.models.dataset import Dataset
from app.privacy.redactor import Redactor, StatefulRedactor
from app.privacy.rules import validate_custom_regex
from app.privacy.settings_service import get_redaction_rules
from app.schemas.datasets import (
    DatasetCommitRequest,
    DatasetCommitResponse,
    DatasetListResponse,
    DatasetSummary,
    DatasetUploadResponse,
    MappingConfig,
    MappingConfirmRequest,
    MappingConfirmResponse,
    MappingSuggestResponse,
)
from app.schemas.privacy import (
    CustomRegexValidateRequest,
    CustomRegexValidateResponse,
    RedactionDiffMessage,
    RedactionPreviewRequest,
    RedactionPreviewResponse,
    RedactionRuleConfig,
    RedactionRuleHit,
)


def _require_dataset(db: Session, dataset_id: str) -> Dataset:
    dataset = get_dataset(db, dataset_id)
    if dataset is None:
        raise AppError(
            code="E_DATASET_NOT_FOUND",
            message=f"未找到数据集：{dataset_id}",
            status_code=404,
            details={"dataset_id": dataset_id},
        )
    return dataset


def list_all_datasets(db: Session) -> DatasetListResponse:
    """获取全部数据集摘要列表，并回填已入库会话数。"""
    rows = list_datasets(db)
    committed_map = count_committed_conversations_by_dataset(db)
    items = []
    for d in rows:
        committed = committed_map.get(d.id, 0)
        effective_row_total = d.row_total if d.row_total > 0 else committed
        items.append(
            DatasetSummary(
                id=d.id,
                name=d.name,
                source_format=d.source_format,
                file_size=d.file_size,
                row_total=effective_row_total,
                committed_conversations=committed,
                row_skipped=d.row_skipped,
                skip_reasons=d.skip_reasons or {},
                sample_mode=d.sample_mode,
                sample_size=d.sample_size,
                created_at=d.created_at,
            )
        )
    return DatasetListResponse(items=items, total=len(items))


def upload_dataset_file(db: Session, file: UploadFile) -> DatasetUploadResponse:
    """流式保存上传文件（≤200MB），执行结构探测并创建数据集记录。"""
    filename = Path(file.filename or "upload.jsonl").name
    source_format = detect_source_format_by_name(filename)

    dataset_id = f"ds_{uuid.uuid4().hex[:12]}"
    uploads_dir = get_settings().resolved_data_dir / "uploads"
    target_path = uploads_dir / f"{dataset_id}.{source_format}"

    file_size = save_upload_stream(file.file, target_path)
    adapter = FileSourceAdapter(target_path, source_format)
    detection = detect_schema(adapter, source_format)

    mapping_payload = detection.mapping.model_dump()
    mapping_payload["_meta"] = {
        "detected_format": detection.detected_format,
        "confidence": detection.confidence,
        "requires_manual": detection.requires_manual,
        "available_fields": detection.available_fields,
    }

    create_dataset_record(
        db,
        dataset_id=dataset_id,
        name=filename,
        source_format=source_format,
        file_path=str(target_path),
        file_size=file_size,
        mapping=mapping_payload,
    )

    return DatasetUploadResponse(
        dataset_id=dataset_id,
        name=filename,
        source_format=source_format,  # type: ignore[arg-type]
        file_size=file_size,
        detected_format=detection.detected_format,
        confidence=detection.confidence,
        requires_manual=detection.requires_manual,
        detected_schema={
            "available_fields": detection.available_fields,
            "mapping": detection.mapping.model_dump(),
        },
    )


def get_mapping_suggestion(db: Session, dataset_id: str) -> MappingSuggestResponse:
    """读取或重新计算数据集的自动字段映射建议。"""
    dataset = _require_dataset(db, dataset_id)
    file_path = Path(dataset.file_path)
    if not file_path.is_file():
        raise AppError(
            code="E_DATASET_FILE_MISSING",
            message="原始上传文件不存在，请重新上传",
            status_code=404,
        )

    adapter = FileSourceAdapter(file_path, dataset.source_format)
    detection = detect_schema(adapter, dataset.source_format)

    return MappingSuggestResponse(
        dataset_id=dataset.id,
        detected_format=detection.detected_format,
        confidence=detection.confidence,
        requires_manual=detection.requires_manual,
        available_fields=detection.available_fields,
        mapping=detection.mapping,
        samples=detection.samples,
    )


def confirm_mapping_and_preview(
    db: Session,
    dataset_id: str,
    payload: MappingConfirmRequest,
) -> MappingConfirmResponse:
    """确认或手改字段映射，全量流式校验坏行并生成 5 条会话预览。"""
    dataset = _require_dataset(db, dataset_id)
    file_path = Path(dataset.file_path)
    if not file_path.is_file():
        raise AppError(
            code="E_DATASET_FILE_MISSING",
            message="原始上传文件不存在，请重新上传",
            status_code=404,
        )

    mapping = payload.mapping
    _validate_mapping(mapping)

    adapter = FileSourceAdapter(file_path, dataset.source_format)
    stats = IngestStats()
    preview = []
    for conv in iter_parsed_conversations(adapter, mapping, stats):
        if len(preview) < 5:
            preview.append(to_preview_conversation(conv))

    update_dataset_mapping(
        db,
        dataset,
        mapping=mapping.model_dump(),
        row_total=stats.row_total,
        row_skipped=stats.row_skipped,
        skip_reasons=stats.skip_reasons,
    )

    time_range: tuple[str, str] | None = None
    if stats.min_started_at and stats.max_started_at:
        time_range = (
            stats.min_started_at.isoformat(),
            stats.max_started_at.isoformat(),
        )

    return MappingConfirmResponse(
        dataset_id=dataset.id,
        mapping=mapping,
        row_total=stats.row_total,
        valid_conversations=stats.valid_conversations,
        row_skipped=stats.row_skipped,
        skip_reasons=stats.skip_reasons,
        time_range=time_range,
        preview=preview,
        parse_errors=stats.error_samples,
    )


def _load_effective_mapping(dataset: Dataset) -> MappingConfig:
    raw_mapping = {k: v for k, v in (dataset.mapping or {}).items() if k != "_meta"}
    mapping = MappingConfig.model_validate(raw_mapping)
    _validate_mapping(mapping)
    return mapping


def _validate_rule_list(rules: list[RedactionRuleConfig]) -> None:
    for rule in rules:
        valid, _, _, err = validate_custom_regex(rule.regex)
        if not valid:
            raise AppError(
                code="E_INVALID_REGEX",
                message=f"脱敏规则「{rule.name}」无效：{err}",
                status_code=400,
                details={"rule_id": rule.id},
            )


def preview_dataset_redaction(
    db: Session,
    dataset_id: str,
    payload: RedactionPreviewRequest,
) -> RedactionPreviewResponse:
    """直接基于上传文件流实时预览脱敏对照与各规则命中统计（原文不落库）。"""
    dataset = _require_dataset(db, dataset_id)
    file_path = Path(dataset.file_path)
    if not file_path.is_file():
        raise AppError(
            code="E_DATASET_FILE_MISSING",
            message="原始上传文件不存在，请重新上传",
            status_code=404,
        )

    mapping = _load_effective_mapping(dataset)
    rules = payload.rules if payload.rules is not None else get_redaction_rules(db)
    _validate_rule_list(rules)

    redactor = Redactor(rules)
    adapter = FileSourceAdapter(file_path, dataset.source_format)
    stats = IngestStats()

    scanned = 0
    all_rule_counts: dict[str, int] = {r.id: 0 for r in redactor.configs}
    hit_diffs: list[RedactionDiffMessage] = []
    fallback_diffs: list[RedactionDiffMessage] = []

    for conv in iter_parsed_conversations(adapter, mapping, stats):
        scanned += 1
        for msg in conv.messages:
            potential_hits = redactor.count_all_rule_hits(msg.content)
            for rid, count in potential_hits.items():
                all_rule_counts[rid] = all_rule_counts.get(rid, 0) + count

            redacted_text, active_hits = redactor.redact_text(msg.content)
            diff_item = RedactionDiffMessage(
                source_id=conv.source_id,
                role=msg.role,
                turn=msg.turn,
                original=msg.content,
                redacted=redacted_text,
                matched_rules=list(active_hits.keys()),
            )
            if active_hits and len(hit_diffs) < payload.preview_items:
                hit_diffs.append(diff_item)
            elif len(fallback_diffs) < payload.preview_items:
                fallback_diffs.append(diff_item)

        if scanned >= payload.sample_limit:
            break

    items = hit_diffs[: payload.preview_items]
    if len(items) < payload.preview_items:
        for fb in fallback_diffs:
            if len(items) >= payload.preview_items:
                break
            items.append(fb)

    rule_stats = [
        RedactionRuleHit(
            rule_id=item.config.id,
            name=item.config.name,
            placeholder=item.config.placeholder,
            enabled=item.config.enabled,
            hit_count=all_rule_counts.get(item.config.id, 0),
            warning=item.config.warning,
        )
        for item in redactor.compiled_rules
    ]
    total_hits = sum(s.hit_count for s in rule_stats if s.enabled)

    return RedactionPreviewResponse(
        dataset_id=dataset.id,
        scanned_conversations=scanned,
        total_hits=total_hits,
        items=items,
        stats=rule_stats,
    )


def validate_regex_on_dataset(
    db: Session,
    payload: CustomRegexValidateRequest,
) -> CustomRegexValidateResponse:
    """校验自定义正则并在指定数据集样本（或内置 100 条基准）上返回实时命中数。"""
    sample_texts: list[str] | None = None
    if payload.dataset_id:
        dataset = _require_dataset(db, payload.dataset_id)
        file_path = Path(dataset.file_path)
        if file_path.is_file():
            mapping = _load_effective_mapping(dataset)
            adapter = FileSourceAdapter(file_path, dataset.source_format)
            stats = IngestStats()
            collected: list[str] = []
            for conv in iter_parsed_conversations(adapter, mapping, stats):
                for msg in conv.messages:
                    collected.append(msg.content)
                    if len(collected) >= 200:
                        break
                if len(collected) >= 200:
                    break
            if collected:
                sample_texts = collected

    valid, hit_count, matches, err = validate_custom_regex(payload.regex, sample_texts)
    return CustomRegexValidateResponse(
        valid=valid,
        hit_count=hit_count,
        sample_matches=matches,
        error=err,
    )


def commit_dataset_conversations(
    db: Session,
    dataset_id: str,
    payload: DatasetCommitRequest,
    message_transformer: MessageTransformer | None = None,
) -> DatasetCommitResponse:
    """按全量或随机采样策略将脱敏后会话批量写入数据库（原文不落库）。"""
    dataset = _require_dataset(db, dataset_id)
    file_path = Path(dataset.file_path)
    if not file_path.is_file():
        raise AppError(
            code="E_DATASET_FILE_MISSING",
            message="原始上传文件不存在，请重新上传",
            status_code=404,
        )

    mapping = _load_effective_mapping(dataset)

    if payload.sample_mode == "random" and not payload.sample_size:
        raise AppError(
            code="E_INVALID_SAMPLE_SIZE",
            message="随机采样模式下必须指定采样条数",
            status_code=400,
        )

    stateful_redactor: StatefulRedactor | None = None
    transformer = message_transformer
    if transformer is None:
        rules = (
            payload.redaction_rules
            if payload.redaction_rules is not None
            else get_redaction_rules(db)
        )
        _validate_rule_list(rules)
        stateful_redactor = StatefulRedactor(rules)
        transformer = stateful_redactor

    adapter = FileSourceAdapter(file_path, dataset.source_format)
    stats = IngestStats()
    conv_iter = iter_parsed_conversations(adapter, mapping, stats)

    if payload.sample_mode == "random" and payload.sample_size:
        selected = reservoir_sample(conv_iter, payload.sample_size)
        committed_convs, committed_msgs = bulk_commit_conversations(
            db,
            dataset=dataset,
            conversations=selected,
            row_total=stats.row_total,
            row_skipped=stats.row_skipped,
            skip_reasons=stats.skip_reasons,
            sample_mode="random",
            sample_size=payload.sample_size,
            message_transformer=transformer,
            stats=stats,
        )
    else:
        committed_convs, committed_msgs = bulk_commit_conversations(
            db,
            dataset=dataset,
            conversations=conv_iter,
            row_total=stats.row_total,
            row_skipped=stats.row_skipped,
            skip_reasons=stats.skip_reasons,
            sample_mode="full",
            sample_size=None,
            message_transformer=transformer,
            stats=stats,
        )

    redaction_stats: list[RedactionRuleHit] = []
    total_redactions = 0
    if stateful_redactor is not None:
        replace_redaction_stats(
            db,
            dataset_id=dataset.id,
            hit_counts=stateful_redactor.hit_counts,
        )
        redaction_stats = stateful_redactor.stats()
        total_redactions = sum(s.hit_count for s in redaction_stats)

    return DatasetCommitResponse(
        dataset_id=dataset.id,
        row_total=stats.row_total,
        committed_conversations=committed_convs,
        committed_messages=committed_msgs,
        row_skipped=stats.row_skipped,
        skip_reasons=stats.skip_reasons,
        sample_mode=payload.sample_mode,
        sample_size=payload.sample_size if payload.sample_mode == "random" else None,
        total_redactions=total_redactions,
        redaction_stats=redaction_stats,
    )


def _validate_mapping(mapping: MappingConfig) -> None:
    if mapping.mode == "nested" and not mapping.messages_field:
        raise AppError(
            code="E_INVALID_MAPPING",
            message="嵌套模式下必须指定消息数组字段（messages_field）",
            status_code=400,
        )
    if not mapping.role_field or not mapping.content_field:
        raise AppError(
            code="E_INVALID_MAPPING",
            message="必须指定角色字段（role_field）与内容字段（content_field）",
            status_code=400,
        )
