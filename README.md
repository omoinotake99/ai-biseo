# AI Biseo

[한국어](README.ko.md)

A Korean-speaking voice assistant for a palm-sized display board (Waveshare ESP32-S3-Touch-LCD-1.54) and a Windows PC.
The board is only ears, mouth and screen; the Gemini Live API does the thinking and the PC runs the tools. It also works with just the PC microphone.
The app's interface is in Korean.

## Features
- **Talk:** press to talk, hands-free mode that answers when you pause, barge-in
- **Weather and search:** Google Search, Open-Meteo, news and Wikipedia
- **PC control:** open apps and sites, volume and media keys, windows, find and open files, screenshots
  (deleting files, installing software and shutting down are left out on purpose)
- **Two brains:** Gemini Live or Claude; just say "클로드 모드로 바꿔 줘" to switch
- **Language quiz:** 20 words, four questions each (word → meaning, sentence → meaning, meaning → word, meaning → sentence); no repeats, missed words come back later
- **Memory, notes, reminders**
- **Personalise:** voice, speed, pitch, tone, four original board characters or your own picture
- **Extend:** drop one Python file into a folder to add a feature

## Hardware

**Built and tested with**

| | Device |
|---|---|
| Board | [Waveshare ESP32-S3-Touch-LCD-1.54](https://docs.waveshare.com/ESP32-S3-Touch-LCD-1.54) (touch, battery included, SKU 33869) |
| PC | Windows 11 with a microphone and speakers |

Key parts: ESP32-S3R8 (16 MB flash, 8 MB PSRAM) · 1.54" 240×240 LCD (ST7789) · touch (CST816) · speaker codec (ES8311) · dual microphones (ES7210) · 2.4 GHz Wi-Fi

**Which one should I buy?**

| Product name | Touch | Battery | Recommendation |
|---|---|---|---|
| **ESP32-S3-Touch-LCD-1.54** | yes | yes | ⭐ **Recommended**, the one this project is tested on |
| ESP32-S3-Touch-LCD-1.54-EN | yes | no | For USB power only; otherwise the same product (untested) |
| ESP32-S3-LCD-1.54 / -EN | no | yes / no | Buttons only (untested) |

- Use a USB-C cable that carries **data**, not a charge-only one.
- Other ESP32-S3 boards have different displays, codecs and pins, so `board_fw` must be adapted first.
- No board? Every feature also works with just the PC microphone.

## Install
1. Download `AIBiseo_Setup_<version>.exe` from [Releases](../../releases) and run it (Windows 10/11, no admin rights).
   It is unsigned, so Windows may warn you: **More info → Run anyway**.
2. Create a key in [Google AI Studio](https://aistudio.google.com/apikey) and paste it in Settings (⚙️).
   Free-tier conversations may be used by Google to improve its products.

**Claude mode (optional):** add a [Claude API key](https://platform.claude.com/) in Settings. It is billed separately from a Claude subscription, and a daily spending limit is built in ($1 by default). To keep costs down, the fixed prompt is cached, web search and quiz grading go to the cheapest model, and trivial questions such as the time are answered locally. Speech is recognised on the PC (a one-time 190 MB download) and spoken with Edge voices.

## Board (optional)
In the 📟 board page, over USB: **1. back up the original flash → 2. install the firmware → 3. save Wi-Fi** (2.4 GHz only).
The stock apps are erased, and the backup restores them. A backup can contain your Wi-Fi password, so keep it private.

Middle button: once to talk, twice for hands-free, hold 3 s for power. Side buttons: volume.

## Privacy
- The key is encrypted by Windows and stays on this PC, as do notes, memories and quiz records.
- **Gemini mode:** your speech, saved memories and tool results (such as file names and window titles) are sent to Google to produce answers.
- **Claude mode and the quiz:** audio stays on the PC; the transcript goes to Anthropic or Google, and text to be spoken goes to Microsoft's Edge voice service.
- In hands-free mode the PC detects speech locally and sends nothing while it is quiet.
- Board and PC authenticate each other, but **audio on your home Wi-Fi is not encrypted**. Do not use it on public networks.

## Build
See the commands in [README.ko.md](README.ko.md#직접-만들기). Python 3.12; firmware needs arduino-cli with esp32 core 3.2.0.

## License
GPL-3.0-or-later; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Not affiliated with Google or Waveshare.
