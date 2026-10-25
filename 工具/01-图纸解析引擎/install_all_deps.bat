@echo off
chcp 65001 >nul
title 技术部依赖一键安装脚本
setlocal enabledelayedexpansion

echo ============================================
echo  技术部依赖一键安装
echo ============================================
echo.

:: ── 1. Python 依赖 ──
echo [1/4] 安装 Python 依赖...
where python >nul 2>&1
if %errorlevel% neq 0 (
    echo   ❌ 未找到 python，请先安装 Python 3.12
    pause
    exit /b 1
)
python --version

pip install ezdxf pymupdf onnxruntime opencv-python-headless numpy openpyxl python-docx 2>&1 | findstr /v "already satisfied"
echo   ✅ Python 依赖安装完成
echo.

:: ── 2. deepdoc 模型 ──
echo [2/4] 检查 deepdoc 模型...
set DEEPDOC_DIR=01b-图纸解析-PDF\models\deepdoc
if exist "%DEEPDOC_DIR%\layout.onnx" (
    echo   ✅ deepdoc 模型已存在（跳过下载）
) else (
    echo   ⬇️  正在从 hf-mirror.com 下载 deepdoc 模型（约99MB）...
    python -c "import os; os.environ['HF_ENDPOINT']='https://hf-mirror.com'; from huggingface_hub import snapshot_download; snapshot_download(repo_id='InfiniFlow/deepdoc', local_dir=r'%DEEPDOC_DIR%', allow_patterns=['layout.onnx','tsr.onnx','det.onnx','rec.onnx','ocr.res'])"
    if exist "%DEEPDOC_DIR%\layout.onnx" (
        echo   ✅ deepdoc 模型下载完成
    ) else (
        echo   ⚠️  deepdoc 模型下载失败，PDF dl模式不可用（rapid/fast模式不受影响）
    )
)
echo.

:: ── 3. 检查 ODA File Converter ──
echo [3/4] 检查 ODA File Converter...
set ODA_PATH=C:\Program Files\ODA\ODAFileConverter 27.1.0\ODAFileConverter.exe
if exist "%ODA_PATH%" (
    echo   ✅ ODA File Converter 已安装
) else (
    echo   ⚠️  ODA File Converter 未安装（v4管线不可用）
    echo   下载地址：https://www.opendesign.com/guestfiles/oda_file_converter
)
echo.

:: ── 4. 检查 AutoCAD 2026 ──
echo [4/4] 检查 AutoCAD 2026 accoreconsole...
set ACAD_PATH=C:\Program Files\Autodesk\AutoCAD 2026\accoreconsole.exe
if exist "%ACAD_PATH%" (
    echo   ✅ AutoCAD 2026 accoreconsole 已安装
) else (
    echo   ⚠️  AutoCAD 2026 未安装（v3备用管线不可用）
)
echo.

echo ============================================
echo  安装完成
echo ============================================
echo.
echo 已安装依赖：
echo   - Python 包：ezdxf, pymupdf, onnxruntime, opencv, numpy, openpyxl, python-docx
echo   - deepdoc 模型（如已下载）
echo.
echo 已内置的工具（免安装）：
echo   - RapidOCR-json v1.1.0（PDF rapid模式）
echo   - PaddleOCR-json v1.4.1（PDF fast模式）
echo.
echo 验证命令：python check_workspace.py
echo.

pause
