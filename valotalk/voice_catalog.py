"""TTS 音色目录、服务器选项等纯常量（供 App 与各混入组共用，避免循环导入）。"""
from __future__ import annotations


_LOCALE_CN = {
    "en-US": "美", "en-GB": "英", "en-AU": "澳", "en-CA": "加", "en-IE": "爱",
    "en-IN": "印", "en-NZ": "新西", "en-ZA": "南非", "en-PH": "菲", "en-SG": "新加",
    "en-HK": "港", "en-KE": "肯", "en-NG": "尼",
}

# (locale, ShortName, 性别, 性格)
_VOICE_RAW = [
    ("en-US", "AnaNeural", "女", "可爱"),
    ("en-US", "AvaNeural", "女", "有表现力"),
    ("en-US", "AvaMultilingualNeural", "女", "有表现力"),
    ("en-US", "AriaNeural", "女", "自信"),
    ("en-US", "EmmaNeural", "女", "开朗清晰"),
    ("en-US", "EmmaMultilingualNeural", "女", "开朗清晰"),
    ("en-US", "JennyNeural", "女", "亲切体贴"),
    ("en-US", "MichelleNeural", "女", "温和"),
    ("en-US", "AndrewNeural", "男", "温暖可信"),
    ("en-US", "AndrewMultilingualNeural", "男", "温暖可信"),
    ("en-US", "BrianNeural", "男", "随性真诚"),
    ("en-US", "BrianMultilingualNeural", "男", "随性真诚"),
    ("en-US", "ChristopherNeural", "男", "权威沉稳"),
    ("en-US", "EricNeural", "男", "冷静理性"),
    ("en-US", "GuyNeural", "男", "有激情"),
    ("en-US", "RogerNeural", "男", "活泼"),
    ("en-US", "SteffanNeural", "男", "冷静理性"),
    ("en-GB", "LibbyNeural", "女", "亲和"),
    ("en-GB", "MaisieNeural", "女", "亲和"),
    ("en-GB", "SoniaNeural", "女", "亲和"),
    ("en-GB", "RyanNeural", "男", "亲和"),
    ("en-GB", "ThomasNeural", "男", "亲和"),
    ("en-AU", "NatashaNeural", "女", "亲和"),
    ("en-AU", "WilliamMultilingualNeural", "男", "亲和"),
    ("en-CA", "ClaraNeural", "女", "亲和"),
    ("en-CA", "LiamNeural", "男", "亲和"),
    ("en-IE", "EmilyNeural", "女", "亲和"),
    ("en-IE", "ConnorNeural", "男", "亲和"),
    ("en-IN", "NeerjaExpressiveNeural", "女", "有表现力"),
    ("en-IN", "NeerjaNeural", "女", "亲和"),
    ("en-IN", "PrabhatNeural", "男", "亲和"),
    ("en-NZ", "MollyNeural", "女", "亲和"),
    ("en-NZ", "MitchellNeural", "男", "亲和"),
    ("en-ZA", "LeahNeural", "女", "亲和"),
    ("en-ZA", "LukeNeural", "男", "亲和"),
    ("en-PH", "RosaNeural", "女", "亲和"),
    ("en-PH", "JamesNeural", "男", "亲和"),
    ("en-SG", "LunaNeural", "女", "亲和"),
    ("en-SG", "WayneNeural", "男", "亲和"),
    ("en-HK", "YanNeural", "女", "亲和"),
    ("en-HK", "SamNeural", "男", "亲和"),
    ("en-KE", "AsiliaNeural", "女", "亲和"),
    ("en-KE", "ChilembaNeural", "男", "亲和"),
    ("en-NG", "EzinneNeural", "女", "亲和"),
    ("en-NG", "AbeoNeural", "男", "亲和"),
    ("en-TZ", "ImaniNeural", "女", "亲和"),
    ("en-TZ", "ElimuNeural", "男", "亲和"),
    # 日语（日服模式用）
    ("ja-JP", "KeitaNeural", "男", "友好"),
    ("ja-JP", "NanamiNeural", "女", "友好"),
]

VOICE_CATALOG: list[tuple[str, str]] = [
    (
        f"{loc}-{name}",
        f"{name.replace('Neural', '').replace('Multilingual', '·多语')}"
        f" | {_LOCALE_CN.get(loc, loc)} | {g} | {p}",
    )
    for loc, name, g, p in _VOICE_RAW
]
VOICE_BY_LABEL = {label: short for short, label in VOICE_CATALOG}
LABEL_BY_VOICE = {short: label for short, label in VOICE_CATALOG}

# 按语言分组的音色（服务器选择决定用哪一组）
VOICE_CATALOG_BY_LANG: dict[str, list[tuple[str, str]]] = {
    "en": [(s, l) for s, l in VOICE_CATALOG if s.startswith("en-")],
    "ja": [(s, l) for s, l in VOICE_CATALOG if s.startswith("ja-")],
}
DEFAULT_VOICE = {
    "en": "en-US-GuyNeural",
    "ja": "ja-JP-KeitaNeural",
}

# 风格预设：(音色, pitch, rate)，None 表示不覆盖
STYLE_PRESETS: dict[str, tuple[str, str, str] | None] = {
    "原声（不调）": None,
    "萝莉音": ("en-US-AnaNeural", "+35Hz", "+15%"),
    "正太音": ("en-US-BrianNeural", "+25Hz", "+12%"),
    "御姐音": ("en-US-AriaNeural", "-20Hz", "-5%"),
    "大叔音": ("en-US-ChristopherNeural", "-25Hz", "-8%"),
    "气泡音": ("en-US-ChristopherNeural", "-35Hz", "-12%"),
    "青年音": ("en-US-BrianNeural", "+5Hz", "+8%"),
}


def preset_for(voice: str, pitch: str, rate: str) -> str | None:
    """按当前音色/音高/语速反推匹配的风格预设名；不匹配返回 None。"""
    for name, preset in STYLE_PRESETS.items():
        if preset and preset == (voice, pitch, rate):
            return name
    return None

PREVIEW_TEXT = "Enemy one tap on A site, watch the flank."

# 游戏服务器（决定队友说什么语言）
# 目前无畏契约只有这几类语音环境，俄服/韩服没有，所以只做英语和日语
SERVER_CHOICES = {
    "港/美服（英语）": "en",
    "日服（日语）": "ja",
}
SERVER_BY_LABEL = dict(SERVER_CHOICES)
LABEL_BY_SERVER = {v: k for k, v in SERVER_CHOICES.items()}
