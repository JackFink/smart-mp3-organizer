# Smart MP3 Organizer (자동 폴더 분류 · 앨범별 정리 · 태그 & 앨범아트 편집기)

Windows, macOS, Linux에서 **단일 실행 파일(`.exe` / `.app`) 하나로 Python 설치 없이 즉시 실행**할 수 있는 MP3 통합 관리 데스크톱 GUI 프로그램입니다.

---

## 1. 단일 실행 파일 다운로드 및 직접 빌드 방법

### 방법 A — GitHub Releases에서 단일 실행 파일 바로 다운로드 (추천)
저장소의 **Releases** 탭(또는 **Actions** 아티팩트)에서 운영체제에 맞는 파일 **1개만 다운로드**해 바로 실행하세요:
- **Windows**: `SmartMP3Organizer-Windows.exe` (설치 불필요, 더블클릭 즉시 실행)
- **macOS**: `SmartMP3Organizer-macOS-App.zip` (압축 해제 후 `SmartMP3Organizer.app` 실행)
- **Linux**: `SmartMP3Organizer-Linux` (`chmod +x SmartMP3Organizer-Linux && ./SmartMP3Organizer-Linux`)

### 방법 B — 내 PC에서 원클릭으로 단일 실행 파일(`.exe` / `.app`) 직접 생성
- **Windows**: `build_windows_exe.bat` 더블클릭 → `dist\SmartMP3Organizer.exe` 단일 파일 자동 생성!
- **macOS**: `chmod +x build_mac_app.command && ./build_mac_app.command` 실행 → `dist/SmartMP3Organizer.app` 및 단일 실행 파일 자동 생성!

---

## 2. 핵심 기능

1. **하위 폴더 포함 전체 MP3 자동 탐색 및 상태 진단**
   - 폴더 선택(또는 창으로 폴더 드래그 앤 드롭) 즉시 내부의 모든 하위 폴더와 MP3 파일을 스캔하여 **앨범별 / 아티스트별 / 태그 누락 / 앨범아트 없음 / 한글 깨짐 의심** 상태를 한눈에 분류합니다.
2. **온라인 음원 태그 & 1000×1000 고화질 앨범아트 자동 검색 (API 키 불필요)**
   - **Apple iTunes (한국/글로벌)** 및 **MusicBrainz / Cover Art Archive** 연동으로 제목, 아티스트, 앨범, 장르, 발매연도, 트랙번호, 고화질 커버 아트를 원클릭·일괄 자동 매칭합니다.
3. **개별 및 다중 선택 일괄 ID3 태그 · 앨범아트 편집**
   - 여러 곡을 동시에 선택해 **장르, 앨범명, 앨범 아티스트, 앨범아트**만 일괄 변경해도 각 곡의 개별 제목·트랙 번호는 안전하게 유지됩니다.
   - Windows 탐색기, macOS Finder/Music, 스마트폰, 차량 오디오 모두에서 호환되는 **ID3v2.3 (UTF-16)** 표준으로 저장합니다.
4. **구형 MP3 깨진 한글(CP949/EUC-KR) 자동 복구 & 파일명→태그 추출**
   - `¾ÆÀÌÀ¯` 처럼 깨진 구형 한글 태그를 자동 감지·복원하며, 태그가 없는 파일은 파일명·폴더명에서 태그를 자동 추론합니다.
5. **규칙 기반 자동 폴더 분류 · Dry-Run 미리보기 · 1클릭 실행 취소(원상복구)**
   - `{album_artist}/{album}/{track} - {title}` 또는 `{genre}/{album_artist}/{album}/{track} - {title}` 등 원하는 규칙으로 실행 전 **예상 폴더 트리**를 미리 확인하고 이동/복사하며, 각 앨범 폴더에 `cover.jpg`를 자동 저장합니다.
   - 모든 폴더 정리 작업은 히스토리에 기록되어 **`↩️ 실행 취소 / 히스토리`** 버튼으로 언제든 원래 폴더와 파일명으로 복구할 수 있습니다.

---

## 3. 소스코드에서 바로 개발/실행하기

- **Windows**: `run_windows.bat` 더블클릭
- **macOS / Linux**:
  ```bash
  chmod +x run_mac.command
  ./run_mac.command
  ```
- **테스트 실행**:
  ```bash
  PYTHONPATH=. pytest -v
  ```
