#!/bin/bash
set -e
cd "$(dirname "$0")"

echo "=========================================================="
echo " Smart MP3 Organizer — macOS 단일 실행 파일(.app) 빌더"
echo "=========================================================="

if ! command -v python3 &> /dev/null; then
    echo "[오류] python3 가 설치되어 있지 않습니다."
    read -p "엔터 키를 누르면 종료합니다..."
    exit 1
fi

if [ ! -d ".venv" ]; then
    echo "[1/3] 빌드용 가상환경(.venv) 생성 중..."
    python3 -m venv .venv
fi

echo "[2/3] 필수 패키지 및 PyInstaller 설치 중..."
./.venv/bin/python -m pip install --upgrade pip >/dev/null
./.venv/bin/python -m pip install -r requirements.txt pyinstaller

echo "[3/3] 단일 실행 파일 빌드 중..."
./.venv/bin/pyinstaller --clean --noconfirm SmartMP3Organizer.spec

echo ""
echo "=========================================================="
echo " 빌드 완료! dist 폴더에 단독 실행 파일이 생성되었습니다:"
echo " - dist/SmartMP3Organizer (단일 바이너리)"
if [ -d "dist/SmartMP3Organizer.app" ]; then
    echo " - dist/SmartMP3Organizer.app (macOS 앱 번들)"
fi
echo "=========================================================="
if command -v open &> /dev/null; then
    open dist
fi
