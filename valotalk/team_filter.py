"""包含式过滤 v3：两步判断，只翻队友语音。

第一步：在已知特工台词表里 → 不翻（确定是游戏配音）
第二步：有任意队友特征 → 翻（位置/战术/交火/数量/中文报点/短句）
第三步：都不匹配 → 不翻（不确定的不翻）

这个方向是「只认队友」，不是「排除特工」。
所以队友特征要够宽，特工排除表要够准。
"""
from __future__ import annotations

import re

# ---- 已知特工台词（精确，不翻）----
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
    "good job", "we got this", "going up", "going down",
    "relax",
    "let's buy", "let's save", "i have extra creds",
    "defuse time running out", "defuse resumed", "defuse successful",
    "enemies remaining", "one enemy remaining", "two enemies remaining",
    "three enemies remaining",
    "安包已放置", "安包已拆除", "发现敌人", "敌人倒下",
    "回合胜利", "回合失败", "赛点", "拆除中", "已安装安包",
}

# ---- 队友特征（有任意一个 = 翻）----
_TEAM_WORDS = {
    # 位置
    "long", "short", "main", "mid", "heaven", "hell", "site",
    "nest", "rafters", "elbow", "window", "catwalk", "spawn",
    # 战术
    "rotate", "push", "hold", "retreat", "flank", "trade", "peek",
    "rush", "retake", "fake", "split", "default", "cover",
    "save", "eco", "force", "defuse", "defusing", "stick", "tap",
    "plant", "swap", "drop",
    # 交火
    "low", "lit", "cracked", "half", "dead", "down", "hit",
    "one shot", "one tap",
    # 数量
    "one", "two", "three", "four", "both", "all", "1", "2", "3", "4",
    # 口语
    "back", "help", "go", "wait", "follow", "watch", "need", "kill",
    "watch your back", "watch out", "trade me", "i am going in",
    "i'm going in", "nice call", "nice",
    # 中文
    "转点", "架枪", "推", "退", "绕后", "补枪", "拉",
    "小心", "背后", "中路", "大道", "小道", "包点",
    "残血", "一枪", "倒了", "死", "血", "枪",
    "有枪", "没钱", "经济局", "保枪", "强起", "全起", "半起",
    "下包", "拆包", "偷包", "假拆", "强拆",
    "上", "下", "左", "右", "这里", "那里", "上面", "下面",
    "我去", "你去", "看下", "看后面", "注意",
}

# ---- 数量+位置 regex ----
_NUM_POS = re.compile(
    r"(one|two|three|four|both|all|1|2|3|4)\s+(?:\w+\s+)?"
    r"(a long|b long|a short|b short|a main|b main|"
    r"a site|b site|mid|heaven|site|main|long|short)",
    re.IGNORECASE,
)


def is_teammate_voice(text: str) -> bool:
    """这是不是队友说话？只翻 True 的内容。"""
    if not text or len(text.strip()) < 1:
        return False
    s = text.strip().lower().strip(".!?,;:")

    # ---- 第一步：已知特工台词 → 不翻 ----
    if s in _AGENT_EXACT:
        return False
    # 模糊匹配特工台词（容 ASR 错）
    import difflib
    for ae in _AGENT_EXACT:
        if abs(len(s) - len(ae)) <= 5:
            if difflib.SequenceMatcher(None, s, ae).ratio() >= 0.82:
                return False

    # ---- 第二步：中文检查 ----
    if re.search(r"[\u4e00-\u9fff]", text):
        zh = re.sub(r"[^\u4e00-\u9fff]", "", text).strip()
        if any(kw in s for kw in _TEAM_WORDS):
            return True
        if 1 <= len(zh) <= 10:
            return True
        return False

    # ---- 第三步：英文队友特征 ----
    # 数量+位置 = 强信号
    if _NUM_POS.search(s):
        return True
    # 任意队友特征词
    words = s.split()
    for w in words:
        if w in _TEAM_WORDS:
            return True
    # 多词组合（2~4词）也算（"rotate to a" "push a short"）
    if 2 <= len(words) <= 4:
        if any(t in s for t in _TEAM_WORDS):
            return True

    return False
