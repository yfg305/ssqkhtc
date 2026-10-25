@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

:: v3 管线批处理包装器 — 解决 accoreconsole 中文路径问题
:: 用法: run_v3.bat <输入DWG路径> <输出目录>
::
:: 原理：将DWG复制到纯英文临时路径，执行提取，再将结果拷贝回输出目录

set DWG_SRC=%~1
set OUT_DIR=%~2
set TMP_DIR=C:\temp\acad_v3_%RANDOM%

if "%DWG_SRC%"=="" (
    echo 用法: run_v3.bat ^<输入DWG路径^> ^<输出目录^>
    pause
    exit /b 1
)

if "%OUT_DIR%"=="" set OUT_DIR=%CD%\_raw

echo ================================
echo  v3 管线 — accoreconsole 提取
echo ================================
echo 源文件: %DWG_SRC%
echo 输出目录: %OUT_DIR%
echo.

:: 创建临时目录
mkdir "%TMP_DIR%" 2>nul
mkdir "%OUT_DIR%" 2>nul

:: 复制DWG到临时目录（英文名）
copy "%DWG_SRC%" "%TMP_DIR%\drawing.dwg" >nul

:: 复制 LISP 脚本
copy "%~dp0dwg_extract_v2.lsp" "%TMP_DIR%" >nul

:: 生成 SCR 脚本
(
echo (setq *output-dir* "%TMP_DIR:/=\%/_raw/")
echo (load "dwg_extract_v2.lsp")
echo (princ)
) > "%TMP_DIR%\run.scr"

:: 执行 accoreconsole
echo 正在提取...
"C:\Program Files\Autodesk\AutoCAD 2026\accoreconsole.exe" /i "%TMP_DIR%\drawing.dwg" /s "%TMP_DIR%\run.scr" /l "Chinese (Simplified)" >nul 2>&1

:: 等待文件写入完成
ping 127.0.0.1 -n 3 >nul

:: 拷贝提取结果
if exist "%TMP_DIR%\_raw" (
    xcopy "%TMP_DIR%\_raw\*" "%OUT_DIR%\" /e /q /y >nul
    echo [OK] 提取完成，输出到 %OUT_DIR%
) else (
    echo [!!] 提取失败，未找到输出文件
)

:: 清理临时目录
rmdir /s /q "%TMP_DIR%" 2>nul

echo.
echo 完成
endlocal
