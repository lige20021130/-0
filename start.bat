@echo off
chcp 65001 >nul
echo ========================================
echo   纳米酶文献提取系统 - 启动脚本
echo ========================================
echo.

REM 检查虚拟环境
if not exist "venv\Scripts\activate.bat" (
    echo [错误] 虚拟环境不存在，请先运行 setup_dirs.py 和安装脚本
    pause
    exit /b 1
)

REM 激活虚拟环境
call venv\Scripts\activate.bat

echo [1/2] 启动后端服务...
echo.
start "纳米酶系统-后端" cmd /k "python main.py"

timeout /t 3 /nobreak >nul

echo [2/2] 启动前端服务...
echo.
start "纳米酶系统-前端" cmd /k "cd frontend && npm run dev"

echo.
echo ========================================
echo   系统启动完成！
echo ========================================
echo.
echo   前端: http://localhost:5173
echo   后端: http://localhost:8000
echo   API文档: http://localhost:8000/docs
echo.
echo   按任意键关闭此窗口（后端和前端将继续运行）
pause >nul
