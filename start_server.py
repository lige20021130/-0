"""
启动脚本：设置 PYTHONPATH 后启动 FastAPI
"""
import sys, os
from pathlib import Path

# 项目根目录
project_root = Path(__file__).parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

os.chdir(project_root)

# 通过环境变量传递 PYTHONPATH，确保 uvicorn 子进程也能找到 src
os.environ["PYTHONPATH"] = str(project_root)

if __name__ == "__main__":
    import uvicorn
    # 用 --module 方式而非字符串对象，避免 uvicorn 内部 import_from_string 找不到 src
    uvicorn.run(
        "src.api.server:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
        factory=False,
    )
