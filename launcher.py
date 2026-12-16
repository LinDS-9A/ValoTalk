"""ValoTalk 启动入口（给 PyInstaller 用）。

PyInstaller 把这个文件当独立脚本运行，所以不能用相对导入。
先设置包路径，再通过绝对导入启动 valotalk。
"""
import os
import sys

# 把 valotalk 包所在目录加进 sys.path，这样 `import valotalk.xxx` 能找到
_here = os.path.dirname(os.path.abspath(__file__))
if hasattr(sys, "_MEIPASS"):
    # PyInstaller 打包后：valotalk 包在 _internal/ 下
    _root = os.path.join(sys._MEIPASS)
else:
    # 开发环境：这个文件在 valotalk/ 里，包就是它自己
    _root = _here
if _root not in sys.path:
    sys.path.insert(0, _root)

# 启动主程序
from valotalk.__main__ import main
main()
