"""按游戏画像给出推荐的修改路线和下一步。"""

from universal_modifier.domain.models.game_profile import (
    GameProfile,
    ModificationRoute,
    RoutePlan,
)
from universal_modifier.domain.models.game_support import SupportVerdict

MEMORY_SCAN_STEPS = (
    "先确认玩家想改什么，以及游戏画面中当前显示的数值",
    "用 scan_game_value 按引擎优先的类型扫描；Unity 优先 float 和 int32",
    "让玩家在游戏里改变一次这个数值，再用 refine_scan 缩小到 10 个候选以内",
    "用 create_modifier 生成修改器，让玩家在右侧输入目标值",
)

SAVE_FILE_STEPS = (
    "让玩家确认哪个位置是他的存档",
    "用 read_file_field 读出字段当前值，和玩家看到的数值核对",
    "用 preview_file_change 让玩家确认改动差异",
    "用 apply_file_change 提交，expected_current 必须填玩家确认过的当前值",
    "提醒玩家回到游戏重新加载存档或重启游戏",
)


def plan_route(profile: GameProfile) -> RoutePlan:
    """根据游戏画像选择路线，返回带理由和步骤的计划。"""
    if profile.support.verdict is SupportVerdict.REFUSED:
        return RoutePlan(
            route=ModificationRoute.REFUSED,
            confidence="高",
            reasons=profile.support.reasons
            or ("安装目录中存在反作弊组件",),
            steps=(
                "直接告诉玩家这款游戏不支持修改",
                "不要开始扫描，也不要尝试任何绕过方式",
            ),
            warnings=profile.support.reasons,
        )

    warnings = (
        profile.support.reasons
        if profile.support.verdict is SupportVerdict.ONLINE_SUSPECTED
        else ()
    )

    editable = [item for item in profile.save_candidates if item.editable_files]
    if editable:
        best = editable[0]
        return RoutePlan(
            route=ModificationRoute.SAVE_FILE,
            confidence="高",
            reasons=(
                f"在{best.label}找到可编辑文件：{best.editable_files[0]}",
                "文件型修改不依赖内存布局，游戏重启后依然有效",
            ),
            steps=SAVE_FILE_STEPS,
            warnings=warnings,
        )

    if profile.adapter_available:
        return RoutePlan(
            route=ModificationRoute.SEMANTIC_ADAPTER,
            confidence="中",
            reasons=(
                "当前游戏有内置语义适配器，可以沿真实对象链重新定位",
            ),
            steps=(
                "按内存流程扫描一次当前值并生成修改器",
                "程序会自动附加语义定位规则",
                "让玩家重启游戏后核对画面数值，两次通过才算持久可用",
            ),
            warnings=warnings,
        )

    if profile.save_candidates:
        locations = "、".join(item.label for item in profile.save_candidates[:3])
        return RoutePlan(
            route=ModificationRoute.MEMORY_SCAN,
            confidence="中",
            reasons=(
                f"在{locations}找到疑似存档，但没有可直接编辑的 JSON/INI 文件",
                "只能先走通用内存扫描",
            ),
            steps=MEMORY_SCAN_STEPS,
            warnings=warnings,
        )

    confidence = (
        "低" if profile.support.verdict is SupportVerdict.ONLINE_SUSPECTED else "中"
    )
    reasons = ["没有在用户目录或安装目录找到本地存档"]
    if profile.support.verdict is SupportVerdict.ONLINE_SUSPECTED:
        reasons.append("游戏带内购或云服务，数值可能在服务器上，成功率较低")
    return RoutePlan(
        route=ModificationRoute.MEMORY_SCAN,
        confidence=confidence,
        reasons=tuple(reasons),
        steps=MEMORY_SCAN_STEPS,
        warnings=warnings,
    )
