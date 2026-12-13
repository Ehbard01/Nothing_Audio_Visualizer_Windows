<div align="center">

# N O T H I N G  <span style="color:#E63946">●</span>  AUDIO VISUALIZER

**A minimalist system audio visualizer for Windows inspired by the Nothing OS aesthetic**

![Platform](https://img.shields.io/badge/PLATFORM-WINDOWS%2010%2F11-080808?style=for-the-badge&logo=windows&logoColor=F1F1EF)
![Python](https://img.shields.io/badge/PYTHON-3.11+-080808?style=for-the-badge&logo=python&logoColor=F1F1EF)
![UI](https://img.shields.io/badge/UI-PYSIDE6-E63946?style=for-the-badge&logo=qt&logoColor=F1F1EF)

</div>

---

## `01` // OVERVIEW

**Nothing Audio Visualizer** is a lightweight desktop application for Windows that captures system audio in real time via WASAPI Loopback—no virtual audio cables required—and turns it into responsive visuals styled after **Nothing** (`#080808` / `#F1F1EF` / `#E63946`).

### Key Features
* **Zero-Setup System Audio Capture** — Works out of the box with any Windows playback device (headphones, speakers, external DACs) via WASAPI Loopback.
* **5 Visualization Modes** — Ranges from a spinning vinyl disc with live album art to a signature Glyph-inspired interface.
* **Windows Media Integration (SMTC)** — Automatically displays the currently playing track title and album artwork from Spotify, Yandex Music, browsers, and other media players.
* **Translucent Overlay Mode** — Frameless, always-on-top desktop widget with adjustable background opacity and free edge/corner resizing.
* **System Tray Support** — Minimize to tray, switch modes on the fly, and optionally launch automatically with Windows.

---

## `02` // VISUALIZATION MODES

| Key | Mode | Description |
| :---: | :--- | :--- |
| **`1`** | **CIRCLE** | Rotating vinyl disc displaying the current track's album art (or a custom image), pulsing with bass frequencies inside a dual radial waveform. |
| **`2`** | **SPECTRUM** | 64-band frequency analyzer with smooth decay, red peak indicators, and high-amplitude glow accents. |
| **`3`** | **WAVE** | Real-time audio oscilloscope waveform with a red gradient fill. |
| **`4`** | **DOT MATRIX** | LED dot-matrix equalizer inspired by Nothing's signature dot-matrix typography and displays. |
| **`5`** | **GLYPH** | Signature Glyph Interface light segments split across bass (red), mid, and high frequencies. |

---

## `03` // SHORTCUTS

| Shortcut | Action |
| :--- | :--- |
| **`1` – `5`** | Switch between visualization modes |
| **`O`** | Toggle **Overlay** mode (frameless, always on top) |
| **`W`** / **`Esc`** | Return to standard window mode |
| **`F11`** | Toggle fullscreen mode |
| **`C`** | Choose a custom image for **Circle** mode *(Drag & Drop is also supported)* |
| **`Ctrl` + `Mouse Wheel`** | Adjust background opacity in **Overlay** mode (12% – 98%) |

---

## `04` // INSTALLATION

### Option A: Standalone Installer (Recommended)
1. Go to the **Releases** tab on the right side of the repository page.
2. Download the latest `NothingAudio_Setup.exe`.
3. Run the installer and follow the on-screen instructions.

### Option B: Run from Source
```bash
git clone [https://github.com/Ehbard01/Nothing_Audio_Visualizer_Windows.git](https://github.com/Ehbard01/Nothing_Audio_Visualizer_Windows.git)
cd Nothing_Audio_Visualizer_Windows

python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

python nothing_audio.py