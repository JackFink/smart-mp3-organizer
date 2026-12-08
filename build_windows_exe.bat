@echo off
chcp 65001 >nul
title Build SmartMP3Organizer.exe (Single-File Executable)
cd /d "%~dp0"

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [오류] Python 3.10 이상이 설치되어 있지 않습니다.
    echo https://www.python.org/downloads/ 에서 설치 후 다시 실행해 주세요.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] 빌드용 가상환경(.venv) 생성 중...
    python -m venv .venv
)

echo [2/3] 필수 패키지 및 PyInstaller 설치 중...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt pyinstaller
if %errorlevel% neq 0 (
    echo [오류] 패키지 설치에 실패했습니다.
    pause
    exit /b 1
)

echo [3/3] 단일 실행 파일(dist\SmartMP3Organizer.exe) 빌드 중...
".venv\Scripts\pyinstaller.exe" --clean --noconfirm SmartMP3Organizer.spec
if %errorlevel% neq 0 (
    echo [오류] 실행 파일 빌드 중 오류가 발생했습니다.
    pause
    exit /b 1
)

echo.
echo ==========================================================
echo  빌드 완료! 단일 실행 파일이 생성되었습니다:
echo  %~dp0dist\SmartMP3Organizer.exe
echo  (이 파일 하나만 어디든 복사해서 Python 없이 바로 실행 가능합니다)
echo ==========================================================
explorer "%~dp0dist"
pause
