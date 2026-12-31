# 포함된 외부 부품 / Third-party components

설치 파일 안의 `_internal\*.dist-info` 폴더에 각 부품의 라이선스 원문이 들어 있습니다.

| 부품 | 라이선스 | 쓰는 곳 |
|---|---|---|
| esptool | GPL-2.0-or-later | 보드 백업·굽기 |
| pystray | LGPL-3.0 | 알림 영역 아이콘 |
| pywebview | BSD-3-Clause | 창 |
| google-genai | Apache-2.0 | 제미나이 연결 |
| anthropic | MIT | 클로드 연결 |
| pywhispercpp, whisper.cpp | MIT | PC 안 음성 인식 (모델 파일은 처음 쓸 때 내려받음, MIT) |
| edge-tts | LGPL-3.0 | 목소리 |
| soundfile, libsndfile | BSD-3-Clause / LGPL-2.1 | 소리 풀기 |
| webrtcvad-wheels | MIT (WebRTC: BSD-3-Clause) | 말소리 감지 |
| sounddevice (PortAudio) | MIT | 마이크·스피커 |
| pyserial | BSD-3-Clause | USB 연결 |
| Pillow | MIT-CMU | 보드 화면 그리기 |
| NumPy | BSD-3-Clause 등 | 소리 처리 |
| Python, PyInstaller | PSF / GPL-2.0 (exe 예외) | 실행 파일 |
| arduino-esp32, ESP-IDF | LGPL-2.1 / Apache-2.0 | 보드 프로그램 |
| `board_fw/**/es8311*`, `es7210*` | Apache-2.0, © Espressif Systems (Wire 용으로 고친 Waveshare 예제판) | 보드 소리 칩 |

인터넷 서비스: Google Gemini API, Claude API, Microsoft Edge 읽어주기, Open-Meteo(CC BY 4.0, 비상업용 무료), Google 뉴스 RSS, 위키백과(CC BY-SA 4.0). 각 서비스의 이용 조건을 따릅니다.
