"""按游戏画像给出推荐的修改路线和下一步。"""

from pathlib import Path

from universal_modifier.domain.models.file_target import ROOT_INSTALL, SQLITE_SUFFIXES

from universal_modifier.domain.models.game_profile import (
    GameProfile,
    ModificationRoute,
    RoutePlan,
)
from universal_modifier.domain.models.game_support import SupportVerdict

MEMORY_SCAN_STEPS = (
    "先确认玩家想改什么，以及游戏画面中当前显示的数值",
    "用 scan_game_value 按引擎优先的类型扫描；Unity 优先 float 和 int32",
    "让玩家在游戏里自然改变数值，再用 refine_scan 筛选到唯一候选",
    "用 create_modifier 生成待试用的修改器，让玩家在右侧输入目标值",
    "写入后让玩家检查实际购买、消耗等操作是否生效，并在右侧记录结果",
)

SAVE_FILE_STEPS = (
    "不知道字段名时，用 find_file_fields 按当前数值查找 JSON/INI 里的候选",
    "用 read_file_field 读出字段当前值，和玩家看到的数值核对",
    "用 preview_file_change 让玩家确认改动差异",
    "用 apply_file_change 提交，expected_current 必须填玩家确认过的当前值",
    "让玩家重新加载存档并检查实际游戏内效果",
)

SQLITE_STEPS = (
    "用 inspect_sqlite 只读检查数据库结构，确认存在可核对的数值字段",
    "用 read_sqlite_field 按已知行键读取当前值，与游戏画面核对；无法确定行时先停止",
    "用 preview_sqlite_change 展示旧值和目标值，请玩家确认",
    "用 apply_sqlite_change 提交，expected_current 填已核对的旧值",
    "让玩家重新加载存档并检查实际游戏内效果",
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

    best = next((item for item in profile.save_candidates if item.editable_files), None)
    install_database = next(
        (name for name in profile.install_config_files if Path(name).suffix.casefold() in SQLITE_SUFFIXES),
        None,
    )
    if best is not None or install_database is not None:
        if best is not None:
            filename, location, label = best.editable_files[0], best.location, best.label
        else:
            filename, location, label = install_database, ROOT_INSTALL, "安装目录"
        database = Path(filename).suffix.casefold() in SQLITE_SUFFIXES
        return RoutePlan(
            route=ModificationRoute.SAVE_FILE,
            confidence="中" if database else "高",
            reasons=(
                f"在{label}找到候选文件：{filename}（location={location}）",
                "核对字段会随画面数值变化后，可通过本地存档试用修改",
            ),
            steps=(
                "让玩家确认存档目录及文件，各次调用都使用该目录在 inspect_game 中的 location。"
                "如果选择其他文件，按所选文件的实际格式执行",
                *(SQLITE_STEPS if database else SAVE_FILE_STEPS),
            ),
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
        )

    if profile.save_candidates:
        locations = "、".join(item.label for item in profile.save_candidates[:3])
        return RoutePlan(
            route=ModificationRoute.MEMORY_SCAN,
            confidence="中",
            reasons=(
                f"在{locations}找到疑似存档，但没有可直接编辑的文本配置或 SQLite 候选文件",
                "只能先走通用内存扫描",
            ),
            steps=MEMORY_SCAN_STEPS,
        )

    return RoutePlan(
        route=ModificationRoute.MEMORY_SCAN,
        confidence="中",
        reasons=("本次检查没有找到可用的本地存档",),
        steps=MEMORY_SCAN_STEPS,
    )
