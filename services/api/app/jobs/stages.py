"""流水线 7 阶段有序注册表（顺序与中文展示名）。"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class StageDef:
    """流水线阶段定义。"""

    key: str
    label: str
    order: int


PIPELINE_STAGES: tuple[StageDef, ...] = (
    StageDef(key="redact", label="脱敏", order=1),
    StageDef(key="label", label="打标", order=2),
    StageDef(key="embed", label="向量化", order=3),
    StageDef(key="cluster", label="聚类", order=4),
    StageDef(key="name", label="命名", order=5),
    StageDef(key="score", label="统计", order=6),
    StageDef(key="evalgen", label="用例生成", order=7),
)

STAGE_LABELS: dict[str, str] = {s.key: s.label for s in PIPELINE_STAGES}
STAGE_KEYS: tuple[str, ...] = tuple(s.key for s in PIPELINE_STAGES)
