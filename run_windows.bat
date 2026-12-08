@echo off
chcp 65001 >nul
title Smart MP3 Organizer Launcher
cd /d "%~dp0"

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [오류] Python이 설치되어 있지 않거나 PATH에 등록되지 않았습니다.
    echo https://www.python.org/downloads/ 에서 Python 3.10 이상을 설치해 주세요.
    echo 설치 시 하단의 "Add python.exe to PATH" 를 반드시 체크해 주세요!
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/2] 최초 실행을 위한 가상환경(.venv)을 생성합니다...
    python -m venv .venv
)

echo [2/2] 필수 패키지 확인 및 설치 중...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo [오류] 패키지 설치 중 문제가 발생했습니다. 인터넷 연결을 확인해 주세요.
    pause
    exit /b 1
)

echo Smart MP3 Organizer를 실행합니다...
start "" ".venv\Scripts\pythonw.exe" main.py
