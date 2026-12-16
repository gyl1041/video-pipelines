@echo off
chcp 936 >nul
cd /d E:\AI\engines\autovideo
title 磁盘清理 - AutoVideo
echo ============================================
echo  磁盘清理：只删历史项目的图片 / 视频 / 音频 / 中间帧
echo  当前短剧《第九特区》的图片、片段、参考图、成片全部保留
echo ============================================
echo.
echo [第 1 步] 预览，下面列出的就是会被删的东西：
echo.
D:\APP\python\python.exe tools\cleanup_disk.py
echo.
set /p GO=确认删除请输入 YES 后回车（直接回车取消）:
if /i not "%GO%"=="YES" (
  echo 已取消，什么都没删。
  pause
  exit /b 0
)
echo.
echo [第 2 步] 开始删除...
echo.
D:\APP\python\python.exe tools\cleanup_disk.py --yes
echo.
echo 全部完成，按任意键关闭。
pause >nul
