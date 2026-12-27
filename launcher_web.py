"""ValoTalk Web 界面打包入口（给 PyInstaller 用）。

PyInstaller 把这个文件当独立脚本运行，所以不能用相对导入。
先把包所在目录加进 sys.path，跑启动早期守卫（解锁隔离标记 + 运行时探测），
再启动 ``valotalk.web_app.main``（本地 Web 壳）。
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

from valotalk.boot import early_guard
from valotalk.envcheck import native_error_dialog

if not early_guard():
    sys.exit(1)

try:
    from valotalk.web_app import main
except Exception as exc:  # noqa: BLE001 —— 启动早期任何导入失败都要兜底成中文提示
    native_error_dialog(
        "ValoTalk 无法启动",
        "界面组件加载失败。常见原因：\n\n"
        "1. 安装包被杀毒软件拦截/隔离 —— 请在杀毒软件隔离区恢复被删文件；\n"
        "2. 下载后未解压、在压缩包内直接双击 —— 请先完整解压到本地文件夹再运行；\n"
        "3. 存放路径含中文或特殊字符 —— 请换到纯英文路径；\n"
        "4. 系统 .NET Framework 版本过低 —— 请安装 .NET Framework 4.8。\n\n"
        f"错误信息：{exc}",
    )
    sys.exit(1)

main()
