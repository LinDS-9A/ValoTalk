"""流水线任务对象：一条语音 / 一条聊天文本的处理单元。"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Job:
    kind: str                 # teammates / me / chat
    pcm: np.ndarray | None = None
    text: str = ""            # chat 已有文本
    detected_lang: str | None = None   # 自动检测出的语种
    asr_backend: str = ""     # cloud / local，用于日志和统计
    t0: float = field(default_factory=time.time)
