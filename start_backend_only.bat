@echo off
chcp 65001 >nul
echo ========================================
echo   纳米酶文献提取系统 - 仅启动后端
echo ========================================
echo.

REM 激活虚拟环境
call venv\Scripts\activate.bat

echo 启动后端服务...
echo.
echo   后端: http://localhost:8000
echo   API文档: http://localhost:8000/docs
echo.

python main.py

pause
