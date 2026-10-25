@echo off
chcp 65001 >nul
title 施工方案编制流水线 — 技能安装脚本

echo ============================================
echo  施工方案编制流水线技能 — 一键安装
echo ============================================
echo.

:: 检测 Python
echo [1/3] 检测 Python 环境...
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [失败] 未检测到 Python，请先安装 Python 3.8+
    echo        下载地址：https://www.python.org/downloads/
    pause
    exit /b 1
)
for /f "tokens=2" %%i in ('python --version 2^>^&1') do echo 检测到 Python %%i

:: 安装依赖
echo.
echo [2/3] 安装 Python 依赖包...
pip install openpyxl python-docx -q
if %errorlevel% neq 0 (
    echo [警告] 依赖安装可能失败，请手动执行：pip install openpyxl python-docx
) else (
    echo [成功] 依赖安装完成
)

:: 复制技能文件
echo.
echo [3/3] 复制技能文件...
set "SCRIPT_DIR=%~dp0"
set "SKILL_NAME=construction-scheme-pipeline"

:: 尝试常见的 CherryStudio 安装路径
set "FOUND="
for %%p in (
    "%LOCALAPPDATA%\Programs\CherryStudio\Data\Skills"
    "%APPDATA%\CherryStudio\Data\Skills"
    "C:\Program Files\CherryStudio\Data\Skills"
    "D:\Program Files\CherryStudio\Data\Skills"
    "D:\Program Files\YFG\Data\Skills"
) do (
    if exist "%%p" (
        echo 找到 CherryStudio Skills 目录：%%p
        if exist "%%p\%SKILL_NAME%" (
            echo [更新] 技能已存在，覆盖更新...
        )

        :: 创建目录结构
        if not exist "%%p\%SKILL_NAME%\scripts" mkdir "%%p\%SKILL_NAME%\scripts"
        if not exist "%%p\%SKILL_NAME%\references" mkdir "%%p\%SKILL_NAME%\references"

        :: 复制文件
        copy /Y "%SCRIPT_DIR%SKILL.md" "%%p\%SKILL_NAME%\SKILL.md" >nul
        copy /Y "%SCRIPT_DIR%scripts\create_template_excel.py" "%%p\%SKILL_NAME%\scripts\create_template_excel.py" >nul
        copy /Y "%SCRIPT_DIR%scripts\read_excel_template.py" "%%p\%SKILL_NAME%\scripts\read_excel_template.py" >nul
        copy /Y "%SCRIPT_DIR%scripts\md_to_docx.py" "%%p\%SKILL_NAME%\scripts\md_to_docx.py" >nul
        copy /Y "%SCRIPT_DIR%references\项目信息登记表模板.md" "%%p\%SKILL_NAME%\references\项目信息登记表模板.md" >nul
        copy /Y "%SCRIPT_DIR%references\项目信息登记表模板.xlsx" "%%p\%SKILL_NAME%\references\项目信息登记表模板.xlsx" >nul
        copy /Y "%SCRIPT_DIR%references\常见施工方案大纲模板.md" "%%p\%SKILL_NAME%\references\常见施工方案大纲模板.md" >nul
copy /Y "%SCRIPT_DIR%references\现行建筑规范标准目录.md" "%%p\%SKILL_NAME%\references\现行建筑规范标准目录.md" >nul

        echo [成功] 技能已安装到：%%p\%SKILL_NAME%
        set "FOUND=1"
    )
)

if not defined FOUND (
    echo [提示] 未找到 CherryStudio 安装目录
    echo        请手动将 "%SCRIPT_DIR%" 文件夹复制到 CherryStudio 的 Skills 目录
    echo        通常位于：CherryStudio安装目录\Data\Skills\
)

echo.
echo ============================================
echo  安装完成！
echo.
echo  请重启 CherryStudio 后，技能即可生效。
echo  向助手说出"编制方案"即可触发。
echo ============================================
echo.
pause
