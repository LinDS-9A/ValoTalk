"""team_filter v4：放宽过滤，宁可多翻也不漏队友语音。

核心问题：v3 太严格，"Careful!" "Good job!" "Come on" 这些
真实队友语音因为没有关键词被跳过。

策略调整：
1. 英文/日文：只要不像特工台词就翻（宽松）
2. 中文：全翻（肯定是队友）
3. 特工台词由 LLM [SKIP] 兜底（不靠规则表）

原则：**翻译优先，过滤靠 LLM**。
"""
from __future__ import annotations

import difflib
import re

# ---- 已知特工台词（只排除这些，其余都翻）----
_AGENT_EXACT = {
    "spike planted", "spike defused", "spike dropped", "spike retrieved",
    "spike spotted", "enemy spotted", "multiple enemies spotted",
    "round won", "round lost", "match point", "switching sides",
    "buy phase", "warmup",
    "watch this", "scatter", "i am the hunter", "nowhere to run",
    "fire in the hole", "here comes the party", "off your feet",
    "they will cower", "the hunt begins", "welcome to my world",
    "don't get in my way", "get out of my way",
    "jokes over you are dead", "jokes over you're dead",
    "where is everyone hiding", "i know exactly where you are",
    "watch them run", "open up the sky", "prepare for hellfire",
    "you will not kill my allies", "your duty is not over",
    "let's turn the tide", "world divided", "initiated",
    "i will handle this", "i've got your trail",
    "monster on the loose", "you want to play let's play",
    "reloading", "need backup", "clutch", "ace", "flawless",
    "going up", "going down",
    "i have extra creds",
    "defuse time running out", "defuse resumed", "defuse successful",
    "enemies remaining", "one enemy remaining", "two enemies remaining",
    "three enemies remaining",
    "安包已放置", "安包已拆除", "发现敌人", "敌人倒下",
    "回合胜利", "回合失败", "赛点", "拆除中", "已安装安包",
}


def is_teammate_voice(text: str) -> bool:
    """这是不是队友说话？只返回 False 表示「确定不是」。

    宽松策略：英文/日文只要不是明确的特工台词就翻。
    由 LLM [SKIP] 兜底过滤残余的特工语音。
    """
    if not text or len(text.strip()) < 1:
        return False
    s = text.strip().lower().strip(".!?,;:")

    # ---- 已知特工台词 → 不翻 ----
    if s in _AGENT_EXACT:
        return False
    # 模糊匹配（容 ASR 错）
    for ae in _AGENT_EXACT:
        if abs(len(s) - len(ae)) <= 5:
            if difflib.SequenceMatcher(None, s, ae).ratio() >= 0.85:
                return False

    # ---- 中文：全翻（肯定是队友）----
    if re.search(r"[\u4e00-\u9fff]", text):
        return True

    # ---- 英文/日文：只要不是空白就翻 ----
    # 理由：队友说话五花八门（"Let's go" "Careful" "Come on"），
    # 用关键词匹配必然漏。特工台词靠 LLM [SKIP] 兜底。
    return True
