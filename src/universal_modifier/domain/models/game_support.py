"""描述一款游戏是否属于本工具的支持范围。"""

from dataclasses import dataclass
from enum import StrEnum


class SupportVerdict(StrEnum):
    """列出对当前游戏的可行性结论。"""

    OFFLINE_LIKELY = "offline_likely"
    ONLINE_SUSPECTED = "online_suspected"
    REFUSED = "refused"


@dataclass(frozen=True, slots=True)
class GameSupportReport:
    """保存可行性结论、原因和命中的证据。"""

    verdict: SupportVerdict
    reasons: tuple[str, ...] = ()
    markers: tuple[str, ...] = ()

    @property
    def summary(self) -> str:
        """生成一句可直接展示给玩家的结论，返回中文文本。"""
        if self.verdict is SupportVerdict.REFUSED:
            return "这款游戏带有反作弊或强制联网组件，本工具不会尝试修改"
        if self.verdict is SupportVerdict.ONLINE_SUSPECTED:
            return "这款游戏包含内购或云服务组件，数值很可能保存在服务器上"
        return "没有发现联网或反作弊组件，可以按单机游戏流程尝试"
