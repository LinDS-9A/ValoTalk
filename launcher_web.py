"""ValoTalk Web 界面打包入口（给 PyInstaller 用）。

PyInstaller 把这个文件当独立脚本运行，所以不能用相对导入。
先把包所在目录加进 sys.path，再启动 ``valotalk.web_app.main``（本地 Web 壳）。
旧 Tk 入口 ``launcher.py`` 保留，不混用。
"""
import os
import sys

_here = os.path.dirname(os.path.abspath(__file__))
if hasattr(sys, "_MEIPASS"):
    # PyInstaller 打包后：包在 _internal/ 下
    _root = sys._MEIPASS
else:
    # 开发环境：这个文件在仓库根，包就在它下面
    _root = _here
if _root not in sys.path:
    sys.path.insert(0, _root)

from valotalk.web_app import main

main()
