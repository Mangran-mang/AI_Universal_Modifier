"""失败尝试的记忆模型，用于避免在同款游戏上重复踩坑。"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from universal_modifier.domain.models.common import new_id, utc_now


class FailureCause(StrEnum):
    """定义常见的失败原因分类。"""

    NO_CANDIDATES = "no_candidates"
    AMBIGUOUS = "ambiguous"
    VALUE_NOT_IN_MEMORY = "value_not_in_memory"
    ONLINE_DATA = "online_data"
    UNSUPPORTED = "unsupported"
    UNSTABLE_LOCATOR = "unstable_locator"
    FILE_UNSUPPORTED = "file_unsupported"
    NO_GAME_EFFECT = "no_game_effect"


FAILURE_CAUSE_LABELS: dict[FailureCause, str] = {
    FailureCause.NO_CANDIDATES: "换了几种数值类型都扫不到",
    FailureCause.AMBIGUOUS: "候选一直收敛不到可用的数量",
    FailureCause.VALUE_NOT_IN_MEMORY: "画面上的数值和内存里的数值对不上",
    FailureCause.ONLINE_DATA: "数值由服务器保管，本地改动会被覆盖",
    FailureCause.UNSUPPORTED: "游戏带反作弊或明确不支持",
    FailureCause.UNSTABLE_LOCATOR: "定位规则在游戏重启后失效",
    FailureCause.FILE_UNSUPPORTED: "存档格式无法直接编辑",
    FailureCause.NO_GAME_EFFECT: "写入后游戏内无效果",
}


@dataclass(frozen=True, slots=True)
class FailureRecord:
    """保存一次放弃尝试的游戏画像、原因和已经试过的方案。"""

    game_key: str
    game_name: str
    engine: str
    cause: FailureCause
    summary: str
    attempted: tuple[str, ...] = ()
    support_verdict: str = ""
    executable_sha256: str = ""
    source: str = "agent"
    id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utc_now)
    trial_key: str = ""

    @property
    def cause_label(self) -> str:
        """返回失败原因的中文说明。"""
        return FAILURE_CAUSE_LABELS[self.cause]
