#!/bin/bash
set -e
cd "$(dirname "$0")"

echo "=========================================="
echo " Smart MP3 Organizer (macOS / Linux)"
echo "=========================================="

if ! command -v python3 &> /dev/null; then
    echo "[오류] python3 가 설치되어 있지 않습니다."
    echo "https://www.python.org/downloads/ 또는 Homebrew(brew install python)로 Python 3.10+를 설치해 주세요."
    read -p "엔터 키를 누르면 종료합니다..."
    exit 1
fi

if [ ! -d ".venv" ]; then
    echo "[1/2] 최초 실행을 위한 가상환경(.venv) 생성 중..."
    python3 -m venv .venv
fi

echo "[2/2] 필수 라이브러리 확인 및 설치 중..."
./.venv/bin/python -m pip install --upgrade pip >/dev/null
./.venv/bin/python -m pip install -r requirements.txt

echo "프로그램을 시작합니다..."
./.venv/bin/python main.py
