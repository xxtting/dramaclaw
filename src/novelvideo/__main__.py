"""支持 ``python -m novelvideo`` 直接运行 CLI。

这样本地部署工具可以直接用当前解释器拉起 API，无需再套一层
``uv run``（多一层包装会干扰子进程的 stdout 管道）。
"""

from novelvideo.cli import main

if __name__ == "__main__":
    main()
