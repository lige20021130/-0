@echo off
chcp 65001 >nul
echo ========================================
echo   纳米酶文献提取系统 - 仅启动前端
echo ========================================
echo.

echo 启动前端服务...
echo.
echo   前端: http://localhost:5173
echo.

cd frontend
npm run dev
