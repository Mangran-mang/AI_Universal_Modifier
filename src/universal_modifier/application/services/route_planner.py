"""按游戏画像给出可选修改路线。

两条并行能力：

- ``plan_route``：给出一条建议路线，保持既有调用方契约；
- ``route_catalogue``：列出全部可选路线和事实，供模型自己判断。

原则是「只给道路，不做决定」：程序负责把可走的路线、适用条件、
代价和风险列清楚，由模型结合玩家目标选，必要时自行组合。
"""

from pathlib import Path

from universal_modifier.domain.models.file_target import ROOT_INSTALL, SQLITE_SUFFIXES
from universal_modifier.domain.models.game_profile import (
    GameProfile,
    ModificationRoute,
    RouteCatalogue,
    RouteOption,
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

ASSET_SCRIPT_STEPS = (
    "先判断这个数值是开局或静态规则，还是对局内实时余额；两者入口不同",
    "让玩家保存并完全退出游戏，避免边写边读",
    "解析资源容器（Unity 用 UnityPy，其他引擎用对应解析器），列出里面的脚本和数据表",
    "定位提供该数值的规则或字段，确认与玩家目标一致",
    "先备份原资源并记录指纹，改完读回复核，再启动游戏用真实行为验证",
    "保留原包副本，随时可以还原原始版本",
)

GAME_MOD_STEPS = (
    "先确认游戏是否自带官方模组加载器和公开 API 文档",
    "按官方格式生成模组文件，放到游戏读取的模组目录",
    "启动游戏加载模组，用官方提供的能力修改目标数值",
    "让玩家在游戏内做一次真实操作确认生效",
    "保留卸载入口，可随时移除模组",
)

EXTERNAL_ANALYSIS_STEPS = (
    "用外部工具导出类与字段结构、资源清单或脚本，得到数值的真实来源",
    "把导出结果作为线索，判断该走资源、存档还是内存中的哪一条",
    "回到本工具已有的预览、备份、写入和复核流程执行，不要用外部工具直接改游戏",
    "让玩家在游戏内验证实际效果",
)


def route_catalogue(profile: GameProfile) -> RouteCatalogue:
    """列出当前游戏的全部可选路线，返回候选清单。"""
    facts = [
        f"引擎：{profile.engine or '未知'}",
        f"主程序：{profile.executable_name or '未知'}",
        f"支持判定：{profile.support.summary}",
        f"存档候选目录：{len(profile.save_candidates)} 个",
        f"安装目录可编辑文件：{len(profile.install_config_files)} 个",
        f"资源包或脚本容器：{len(profile.asset_bundles)} 个",
        f"官方模组支持：{'有' if profile.mod_support else '未发现'}",
        f"可用外部分析工具：{'、'.join(profile.external_tools) or '无'}",
    ]
    options: list[RouteOption] = [
        _save_option(profile),
        _adapter_option(profile),
        _memory_option(profile),
        _asset_option(profile),
        _mod_option(profile),
        _external_option(profile),
    ]
    if profile.support.verdict is SupportVerdict.REFUSED:
        options.append(
            RouteOption(
                route=ModificationRoute.REFUSED,
                available=False,
                confidence="高",
                reasons=profile.support.reasons
                or ("安装目录中存在反作弊组件，任何写入都可能触发封禁",),
                steps=("把原因如实告诉玩家", "不要尝试绕过反作弊或探测服务器"),
                warnings=("这一条是硬边界，不因玩家坚持而改变",),
            )
        )
    return RouteCatalogue(options=tuple(options), facts=tuple(facts))


def _save_option(profile: GameProfile) -> RouteOption:
    """生成存档路线选项，返回路线。"""
    best = next((item for item in profile.save_candidates if item.editable_files), None)
    install_database = next(
        (
            name
            for name in profile.install_config_files
            if Path(name).suffix.casefold() in SQLITE_SUFFIXES
        ),
        None,
    )
    if best is None and install_database is None:
        return RouteOption(
            route=ModificationRoute.SAVE_FILE,
            available=False,
            confidence="低",
            reasons=("找到的存档里没有可直接编辑的明文配置或数值字段",),
            warnings=("二进制或加密存档需要专用适配器，不要硬写",),
        )
    if best is not None:
        filename, location, label = best.editable_files[0], best.location, best.label
    else:
        filename, location, label = install_database or "", ROOT_INSTALL, "安装目录"
    database = Path(filename).suffix.casefold() in SQLITE_SUFFIXES
    return RouteOption(
        route=ModificationRoute.SAVE_FILE,
        available=True,
        confidence="中" if database else "高",
        requires=(f"可编辑文件：{filename}（location={location}）",),
        reasons=(
            f"在{label}找到候选文件：{filename}（location={location}）",
            "字段能随画面数值一起变化时，改文件比改内存稳定得多",
        ),
        steps=(
            f"让玩家确认存档目录与文件，之后各次调用都带 location={location}",
            *(SQLITE_STEPS if database else SAVE_FILE_STEPS),
        ),
    )


def _adapter_option(profile: GameProfile) -> RouteOption:
    """生成语义适配器路线选项，返回路线。"""
    if not profile.adapter_available:
        return RouteOption(
            route=ModificationRoute.SEMANTIC_ADAPTER,
            available=False,
            confidence="低",
            reasons=("这款游戏没有内置语义适配器",),
        )
    return RouteOption(
        route=ModificationRoute.SEMANTIC_ADAPTER,
        available=True,
        confidence="中",
        requires=("当前游戏有内置适配器，可沿真实对象链重新定位",),
        reasons=("语义定位不依赖字节特征，重启后仍能重新走表链",),
        steps=(
            "按内存流程扫描一次当前值并生成修改器",
            "程序会自动附加语义定位规则",
            "让玩家重启游戏后核对画面数值，两次通过才算持久可用",
        ),
    )


def _memory_option(profile: GameProfile) -> RouteOption:
    """生成通用内存路线选项，返回路线。"""
    reasons = [
        "找不到可编辑存档时，通用内存扫描是唯一能覆盖运行中数值的办法",
    ]
    if profile.save_candidates:
        reasons.append("已经找到存档目录，但它不含可直接编辑的数值字段")
    return RouteOption(
        route=ModificationRoute.MEMORY_SCAN,
        available=True,
        confidence="中",
        requires=("游戏正在运行，且目标数值显示在画面上",),
        reasons=tuple(reasons),
        steps=MEMORY_SCAN_STEPS,
        warnings=(
            "写入后读回正确但游戏行为不变时，说明改到的只是副本，应尽早换路线",
        ),
    )


def _asset_option(profile: GameProfile) -> RouteOption:
    """生成资源包脚本路线选项，返回路线。"""
    if not profile.asset_bundles:
        return RouteOption(
            route=ModificationRoute.ASSET_SCRIPT,
            available=False,
            confidence="低",
            reasons=("没有识别到可解析的资源容器",),
        )
    names = "、".join(profile.asset_bundles[:3])
    return RouteOption(
        route=ModificationRoute.ASSET_SCRIPT,
        available=True,
        confidence="高",
        requires=(
            f"可解析的资源容器：{names}",
            "能解析容器内脚本或数据表的解析器（Unity 可用 UnityPy）",
        ),
        reasons=(
            "很多游戏把开局数值和平衡参数写成脚本或数据表放进资源包",
            "改这里天然持久，不受对象重建影响，也不会被每次启动覆盖",
        ),
        steps=ASSET_SCRIPT_STEPS,
        warnings=(
            "必须在游戏关闭时修改，并先备份原资源文件",
            "只适用于脚本或数据类内容，二进制逻辑块需要专门适配",
        ),
    )


def _mod_option(profile: GameProfile) -> RouteOption:
    """生成官方模组路线选项，返回路线。"""
    if not profile.mod_support:
        return RouteOption(
            route=ModificationRoute.GAME_MOD,
            available=False,
            confidence="低",
            reasons=("没有发现游戏自带官方模组加载器",),
        )
    return RouteOption(
        route=ModificationRoute.GAME_MOD,
        available=True,
        confidence="高",
        requires=("游戏自带官方模组加载器和公开 API",),
        reasons=("用官方接口改数值最安全，走的是游戏自己的逻辑，商店和结算都认账",),
        steps=GAME_MOD_STEPS,
        warnings=("能力受官方 API 限制，不能做 API 不提供的事情",),
    )


def _external_option(profile: GameProfile) -> RouteOption:
    """生成外部逆向分析路线选项，返回路线。"""
    tools = "、".join(profile.external_tools)
    return RouteOption(
        route=ModificationRoute.EXTERNAL_ANALYSIS,
        available=True,
        confidence="中" if profile.external_tools else "低",
        requires=(
            (f"已安装的外部分析工具：{tools}",)
            if profile.external_tools
            else ("需要玩家自行安装外部逆向导出工具，见 外部工具说明.md",)
        ),
        reasons=(
            "前面几条走不通时，先搞清楚数值由哪段代码或哪张表提供，比盲目重试更省时间",
        ),
        steps=EXTERNAL_ANALYSIS_STEPS,
        warnings=(
            "外部工具由玩家自行安装，来源和许可证由玩家确认",
            "外部工具只用于分析，真正写入仍走本工具的备份与复核流程",
        ),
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
