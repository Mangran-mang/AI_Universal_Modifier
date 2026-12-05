"""随应用分发、可通过普通经验检索工具读取的实测记录。"""

from datetime import datetime, timezone
from pathlib import Path

from universal_modifier.domain.models.experience import ExperienceRecord, MethodKind, MethodScope
from universal_modifier.infrastructure.game.mods.meme_mayhem_gold import supports_gold_mod


def verified_lessons(directory: Path) -> list[ExperienceRecord]:
    verified_at = datetime(2026, 12, 4, tzinfo=timezone.utc)
    records = [ExperienceRecord(
        id="verified-gameplay-purchase-v1",
        game_key="*", game_name="通用方法", scope=MethodScope.GENERAL,
        task="区分显示余额与可消费金币，并验证购买效果",
        method_kind=MethodKind.DIAGNOSTIC,
        steps=(
            "先区分开局基础值和当前局即时余额，按玩家目标选择入口。",
            "读回与画面或购买结果不一致时，记录本次候选无效。优先检查本地可读规则中数值的发放、读取和扣除是否使用同一钱包。",
            "有匹配版本的专用适配器时核对其生效时机、备份和还原能力。其他游戏需独立确认格式和规则。",
            "记录购买前余额、标价、实际扣款与获得的物品或属性；若有折扣、返现或战斗收入，单独核算。",
        ),
        why_success="一次受控购买能同时验证余额是否被玩法读取、扣款是否正确、商品是否交付。",
        evidence="来自《超级键盘侠》的一次实测；跨游戏可复用的是验证方法，各款游戏的数据位置需独立确认。",
        tags=("金币", "金钱", "余额", "购买", "商店", "gold", "显示值", "开局"),
        source="verified", created_at=verified_at,
    )]
    if supports_gold_mod(directory):
        records.append(ExperienceRecord(
            id="verified-meme-mayhem-campaign-gold-02447",
            game_key=str(directory.resolve()).casefold(), game_name="超级键盘侠（Meme Mayhem）",
            scope=MethodScope.GAME, method_kind=MethodKind.FILE_CONFIG,
            task="普通单人对局开局金币与商店扣款（Steam 0.24.47）",
            steps=(
                "确认目标是普通战役的新开局基础金币。本入口在开局发放时生效，角色加成另计。",
                "保存退出游戏，在修改器右侧「普通对局 · 开局金币」填写金额，点「应用到普通对局」。适配器核对资源版本并保留原包。",
                "启动游戏，从「开喷」新开普通对局，核对余额、商店实际扣款和购买效果。需要恢复时退出游戏，点「还原原版金币」。",
            ),
            why_success=(
                "战役资源中的 CampaignDataHelper.GetCampaignStartGold 提供开局基础值，"
                "RunManager 加上角色加成后通过 StageGoldSystem.AwardGameGold 发放。"
                "StageShopSystem.AttemptSpendGold 读取同一个 StageGoldSystem 钱包并按价格扣款。"
            ),
            evidence="实机开局 10,000，首战后 10,025；第 5 战购买「能量回复」，10,100 − 45 = 10,055，能量回复从 10 升至 50。原包副本还原后 SHA-256 一致。",
            tags=("金币", "金钱", "余额", "开局", "单人模式", "Unity", "gold", "购买", "商店"),
            source="verified", created_at=verified_at,
        ))
    return records
