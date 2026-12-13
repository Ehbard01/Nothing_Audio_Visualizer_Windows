import sys, os, json, math, ctypes, asyncio, threading, warnings, traceback

if sys.platform == "win32":
    try:
        ctypes.windll.ole32.OleInitialize(None)
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("nothing.audio.visualizer.1.0")
    except Exception:
        pass

import numpy as np
import soundcard as sc
from PySide6.QtCore import Qt, QTimer, QPoint, QPointF, QRectF, QRect
from PySide6.QtGui import (
    QPainter, QColor, QPen, QFont, QBrush, QKeySequence, QShortcut,
    QLinearGradient, QPainterPath, QPixmap, QImage, QIcon, QAction
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton,
    QHBoxLayout, QVBoxLayout, QSlider, QComboBox, QFileDialog,
    QSystemTrayIcon, QMenu, QFrame
)

warnings.filterwarnings("ignore", message="data discontinuity in recording")

try:
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as MediaManager
    from winrt.windows.storage.streams import DataReader
    HAS_WINRT = True
except Exception:
    HAS_WINRT = False

BG = "#080808"
WHITE = "#F1F1EF"
RED = "#E63946"
MUTED = "#777777"
RESIZE_MARGIN = 10

APP_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "NothingAudio")
os.makedirs(APP_DIR, exist_ok=True)
CONFIG_PATH = os.path.join(APP_DIR, "settings.json")
BOOT_LOG_PATH = os.path.join(APP_DIR, "boot.log")


def get_autostart_enabled():
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, "NothingAudioVisualizer")
            return True
    except Exception:
        return False


def set_autostart_enabled(enable: bool):
    if sys.platform != "win32":
        return
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE) as key:
            if enable:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}"'
                else:
                    pythonw = sys.executable.replace("python.exe", "pythonw.exe")
                    cmd = f'"{pythonw}" "{os.path.abspath(__file__)}"'
                winreg.SetValueEx(key, "NothingAudioVisualizer", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, "NothingAudioVisualizer")
                except FileNotFoundError:
                    pass
    except Exception:
        pass


def create_app_icon():
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QBrush(QColor("#0D0D0D")))
    p.setPen(QPen(QColor("#333333"), 2))
    p.drawRoundedRect(4, 4, 56, 56, 16, 16)
    p.setPen(QPen(QColor(WHITE), 3))
    p.drawEllipse(16, 16, 32, 32)
    p.setBrush(QBrush(QColor(RED)))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(26, 26, 12, 12)
    p.end()
    return QIcon(pm)


class MediaTracker:
    def __init__(self):
        self.lock = threading.Lock()
        self.cover_bytes = None
        self.track_title = ""
        self.running = True
        if HAS_WINRT:
            self.thread = threading.Thread(target=self._run_loop, daemon=True)
            self.thread.start()

    def _run_loop(self):
        if sys.platform == "win32":
            try:
                ctypes.windll.ole32.CoInitializeEx(None, 0x0)
            except Exception:
                pass
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._poll())
        finally:
            loop.close()

    async def _poll(self):
        last_sig = None
        while self.running:
            try:
                mgr = await MediaManager.request_async()
                session = mgr.get_current_session()
                if session:
                    props = await session.try_get_media_properties_async()
                    title = f"{props.artist} — {props.title}".strip(" —") if props else ""
                    if title != last_sig:
                        last_sig = title
                        img_data = None
                        if props and props.thumbnail:
                            stream = await props.thumbnail.open_read_async()
                            size = stream.size
                            if size > 0:
                                reader = DataReader(stream)
                                await reader.load_async(size)
                                buf = bytearray(size)
                                reader.read_bytes(buf)
                                img_data = bytes(buf)
                        with self.lock:
                            self.track_title = title
                            self.cover_bytes = img_data
                else:
                    if last_sig is not None:
                        last_sig = None
                        with self.lock:
                            self.track_title = ""
                            self.cover_bytes = None
            except Exception:
                pass
            await asyncio.sleep(1.5)

    def get_media(self):
        with self.lock:
            return self.track_title, self.cover_bytes


class Capture:
    def __init__(self):
        self.lock = threading.Lock()
        self.data = np.zeros(8192, dtype=np.float32)
        self.level = 0.0
        self.running = False
        self.error = ""
        self.thread = None

    def start(self, name=None):
        self.stop()
        self.error = ""
        self.running = True
        self.thread = threading.Thread(target=self.worker, args=(name,), daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=1)

    def worker(self, name):
        if sys.platform == "win32":
            try:
                ctypes.windll.ole32.CoInitializeEx(None, 0x0)
            except Exception:
                pass
        try:
            speakers = sc.all_speakers()
            sp = next((x for x in speakers if x.name == name), None) if name else None
            sp = sp or sc.default_speaker()
            if sp is None:
                raise RuntimeError("No Windows output device found")
            mic = sc.get_microphone(id=str(sp.name), include_loopback=True)
            with mic.recorder(samplerate=44100, channels=2, blocksize=2048) as rec:
                while self.running:
                    a = rec.record(numframes=2048)
                    mono = np.mean(a, axis=1).astype(np.float32)
                    lvl = float(np.sqrt(np.mean(mono * mono) + 1e-12))
                    with self.lock:
                        self.data = np.concatenate((self.data, mono))[-8192:]
                        self.level = min(1.0, lvl * 4.5)
        except Exception as e:
            self.error = str(e)
            self.running = False

    def get(self):
        with self.lock:
            return self.data.copy(), self.level, self.error


class Visual(QWidget):
    def __init__(self, cap, media):
        super().__init__()
        self.cap = cap
        self.media = media
        self.kind = "circle"
        self.sens = 1.8
        self.smooth = np.zeros(72)
        self.peaks = np.zeros(72)
        self.peak_vel = np.zeros(72)
        self.overlay_mode = False
        self.overlay_alpha = 125

        self.custom_pixmap = None
        self.custom_path = ""
        self.auto_pixmap = None
        self._last_cover_bytes = None
        self.disc_angle = 0.0
        self.setMinimumSize(180, 140)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_custom_image(self, path):
        if path and os.path.exists(path):
            pm = QPixmap(path)
            if not pm.isNull():
                self.custom_pixmap = pm
                self.custom_path = path
                return True
        self.custom_pixmap = None
        self.custom_path = ""
        return False

    def _get_active_pixmap(self):
        if self.custom_pixmap is not None:
            return self.custom_pixmap
        _, cover_bytes = self.media.get_media()
        if cover_bytes is not self._last_cover_bytes:
            self._last_cover_bytes = cover_bytes
            if cover_bytes:
                img = QImage.fromData(cover_bytes)
                self.auto_pixmap = QPixmap.fromImage(img) if not img.isNull() else None
            else:
                self.auto_pixmap = None
        return self.auto_pixmap

    def fft(self, a, bins=72):
        if len(a) < 2048:
            return np.zeros(bins)
        a = a[-4096:]
        win = np.hanning(len(a))
        s = np.abs(np.fft.rfft(a * win))
        chunks = np.array_split(s[3:1800], bins)
        v = np.array([np.sqrt(np.mean(c * c)) if len(c) else 0 for c in chunks])
        v = np.clip(np.log1p(v * 18) / 3.0 * self.sens, 0, 1)

        if self.smooth.shape != v.shape:
            self.smooth = np.zeros_like(v)
            self.peaks = np.zeros_like(v)
            self.peak_vel = np.zeros_like(v)

        self.smooth = self.smooth * 0.68 + v * 0.32

        for i in range(bins):
            if self.smooth[i] >= self.peaks[i]:
                self.peaks[i] = self.smooth[i]
                self.peak_vel[i] = 0.0
            else:
                self.peak_vel[i] += 0.0025
                self.peaks[i] = max(0.0, self.peaks[i] - self.peak_vel[i])
        return self.smooth

    def paintEvent(self, event):
        p = QPainter(self)
        if not p.isActive():
            return
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            w, h = self.width(), self.height()

            if self.overlay_mode:
                bg_color = QColor(8, 8, 8, self.overlay_alpha)
                p.setBrush(QBrush(bg_color))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(0, 0, w, h, 14, 14)
            else:
                p.fillRect(self.rect(), QColor(BG))

            dot_col = QColor(255, 255, 255, 22) if self.overlay_mode else QColor("#1D1D1D")
            p.setPen(QPen(dot_col, 1.2))
            for x in range(18, w - 8, 18):
                for y in range(18, h - 8, 18):
                    p.drawPoint(x, y)

            a, lvl, err = self.cap.get()
            track_title, _ = self.media.get_media()

            border_col = QColor(255, 255, 255, 45) if self.overlay_mode else QColor("#2A2A2A")
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(border_col, 1))
            p.drawRoundedRect(6, 6, w - 12, h - 12, 10, 10)

            if self.overlay_mode:
                p.setPen(QPen(QColor(255, 255, 255, 90), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(w - 16, h - 9, w - 9, h - 16)
                p.drawLine(w - 12, h - 9, w - 9, h - 12)

            p.setPen(QColor(WHITE))
            p.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
            p.drawText(22, 28, "NOTHING // AUDIO")

            pulse_r = int(4 + lvl * 4)
            p.setBrush(QBrush(QColor(230, 57, 70, 70)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPoint(155, 24), pulse_r + 3, pulse_r + 3)
            p.setBrush(QBrush(QColor(RED)))
            p.drawEllipse(QPoint(155, 24), 4, 4)

            if track_title and w > 380:
                p.setPen(QColor("#CCCCCC" if self.overlay_mode else "#AAAAAA"))
                p.setFont(QFont("Segoe UI", 8))
                short_title = (track_title[:42] + "…") if len(track_title) > 43 else track_title
                p.drawText(
                    QRectF(175, 14, w - 196, 20),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    f"♫  {short_title}"
                )

            line_col = QColor(255, 255, 255, 32) if self.overlay_mode else QColor("#2A2A2A")
            p.setPen(QPen(line_col, 1))
            p.drawLine(20, 38, w - 20, 38)
            p.drawLine(20, h - 32, w - 20, h - 32)

            top, bottom = 48, h - 40

            if self.kind == "circle":
                v = self.fft(a, 72)
                bass = float(np.mean(v[:10]))
                cx, cy = w / 2.0, (top + bottom) / 2.0
                avail_r = max(20.0, min(w, bottom - top) * 0.44)

                base_r = avail_r * 0.46
                pulse = bass * (avail_r * 0.14)
                r_circle = base_r + pulse
                max_wave = avail_r - r_circle

                glow_r = r_circle + max_wave * (0.35 + bass * 0.55)
                glow_grad = QLinearGradient(cx - glow_r, cy - glow_r, cx + glow_r, cy + glow_r)
                glow_grad.setColorAt(0.0, QColor(230, 57, 70, int(35 + bass * 65)))
                glow_grad.setColorAt(1.0, QColor(241, 241, 239, int(15 + bass * 35)))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(glow_grad))
                p.drawEllipse(QPointF(cx, cy), glow_r, glow_r)

                n_pts = 144
                wave_path = QPainterPath()
                inner_wave_path = QPainterPath()
                for i in range(n_pts + 1):
                    idx = i % n_pts
                    spec_idx = idx if idx < 72 else (143 - idx)
                    val = v[spec_idx]
                    angle = (2.0 * math.pi * idx / n_pts) - math.pi / 2.0

                    r_out = r_circle + 6 + val * max_wave * 0.92
                    r_in = r_circle + 3 + val * max_wave * 0.48

                    px_o = cx + math.cos(angle) * r_out
                    py_o = cy + math.sin(angle) * r_out
                    px_i = cx + math.cos(angle) * r_in
                    py_i = cy + math.sin(angle) * r_in

                    if i == 0:
                        wave_path.moveTo(px_o, py_o)
                        inner_wave_path.moveTo(px_i, py_i)
                    else:
                        wave_path.lineTo(px_o, py_o)
                        inner_wave_path.lineTo(px_i, py_i)

                wave_path.closeSubpath()
                inner_wave_path.closeSubpath()

                p.setBrush(QBrush(QColor(230, 57, 70, 42)))
                p.setPen(QPen(QColor(230, 57, 70, 95), 4))
                p.drawPath(wave_path)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(RED), 1.8))
                p.drawPath(wave_path)

                p.setPen(QPen(QColor(241, 241, 239, 180), 1.4))
                p.drawPath(inner_wave_path)

                rays = 72
                for i in range(rays):
                    spec_idx = i if i < 36 else (71 - i)
                    val = v[spec_idx * 2]
                    angle = (2.0 * math.pi * i / rays) - math.pi / 2.0
                    r1 = r_circle + 4
                    r2 = r1 + 3 + val * max_wave * 0.85
                    p1 = QPointF(cx + math.cos(angle) * r1, cy + math.sin(angle) * r1)
                    p2 = QPointF(cx + math.cos(angle) * r2, cy + math.sin(angle) * r2)
                    col = QColor(RED if (val > 0.65 or i % 6 == 0) else WHITE)
                    col.setAlpha(210)
                    p.setPen(QPen(col, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    p.drawLine(p1, p2)

                pm = self._get_active_pixmap()
                p.save()
                clip = QPainterPath()
                clip.addEllipse(QPointF(cx, cy), r_circle, r_circle)
                p.setClipPath(clip)

                if pm is not None and not pm.isNull():
                    if lvl > 0.02:
                        self.disc_angle = (self.disc_angle + 0.25 + bass * 0.8) % 360.0
                    p.translate(cx, cy)
                    p.rotate(self.disc_angle)
                    target_size = max(1, int(r_circle * 2.05))
                    scaled = pm.scaled(
                        target_size, target_size,
                        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                        Qt.TransformationMode.SmoothTransformation
                    )
                    sx = (scaled.width() - target_size) // 2
                    sy = (scaled.height() - target_size) // 2
                    p.drawPixmap(
                        QRectF(-r_circle, -r_circle, r_circle * 2, r_circle * 2),
                        scaled,
                        QRectF(sx, sy, target_size, target_size)
                    )
                    p.setBrush(QBrush(QColor(0, 0, 0, 35)))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.drawEllipse(QPointF(0, 0), r_circle, r_circle)
                else:
                    disc_bg = QColor(17, 17, 17, 150) if self.overlay_mode else QColor("#111111")
                    p.fillRect(QRectF(cx - r_circle, cy - r_circle, r_circle * 2, r_circle * 2), disc_bg)
                    p.setPen(QPen(QColor(255, 255, 255, 30) if self.overlay_mode else QColor("#242424"), 1))
                    for ring in (0.35, 0.55, 0.75, 0.9):
                        p.drawEllipse(QPointF(cx, cy), r_circle * ring, r_circle * ring)
                    p.setBrush(QBrush(QColor(RED)))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.drawEllipse(QPointF(cx, cy), r_circle * 0.16, r_circle * 0.16)
                    p.setBrush(QBrush(QColor(BG)))
                    p.drawEllipse(QPointF(cx, cy), r_circle * 0.05, r_circle * 0.05)

                p.restore()
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(WHITE), 2.2))
                p.drawEllipse(QPointF(cx, cy), r_circle, r_circle)

            elif self.kind == "spectrum":
                v = self.fft(a, 64)
                gap = 4
                bw = max(2.0, (w - 48 - 63 * gap) / 64.0)
                for i, z in enumerate(v):
                    x = 24 + i * (bw + gap)
                    bh = max(2.0, (bottom - top) * z)
                    y = bottom - bh
                    is_accent = (i < 4 or i > 58 or z > 0.78)
                    if z > 0.55:
                        glow = QColor(RED if is_accent else WHITE)
                        glow.setAlpha(45)
                        p.fillRect(QRectF(x - 2, y - 2, bw + 4, bh + 4), glow)
                    p.setBrush(QBrush(QColor(RED if is_accent else WHITE)))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.drawRoundedRect(QRectF(x, y, bw, bh), 1.5, 1.5)
                    py = bottom - max(2.0, (bottom - top) * self.peaks[i])
                    p.fillRect(QRectF(x, max(top, py - 4), bw, 2.2), QColor(RED))

            elif self.kind == "wave":
                cy = (top + bottom) / 2.0
                p.setPen(QPen(QColor(255, 255, 255, 35) if self.overlay_mode else QColor("#282828"), 1, Qt.PenStyle.DashLine))
                p.drawLine(24, int(cy), w - 24, int(cy))
                data = a[-min(len(a), max(300, w * 2)):]
                idx = np.linspace(0, len(data) - 1, max(2, w - 48)).astype(int)
                data = data[idx]
                path = QPainterPath()
                fill_path = QPainterPath()
                fill_path.moveTo(24, cy)
                for i, z in enumerate(data):
                    px = 24 + i
                    py = max(top, min(bottom, cy - float(z) * (bottom - top) * 0.45 * self.sens))
                    if i == 0:
                        path.moveTo(px, py)
                    else:
                        path.lineTo(px, py)
                    fill_path.lineTo(px, py)
                fill_path.lineTo(24 + len(data) - 1, cy)
                fill_path.closeSubpath()
                grad = QLinearGradient(0, top, 0, bottom)
                grad.setColorAt(0.0, QColor(230, 57, 70, 90))
                grad.setColorAt(0.5, QColor(230, 57, 70, 15))
                grad.setColorAt(1.0, QColor(230, 57, 70, 90))
                p.fillPath(fill_path, grad)
                p.setPen(QPen(QColor(230, 57, 70, 60), 6))
                p.drawPath(path)
                p.setPen(QPen(QColor(RED), 2))
                p.drawPath(path)

            elif self.kind == "dots":
                v = self.fft(a, 64)
                cols, rows = 36, 14
                dx = (w - 56) / cols
                dy = (bottom - top) / rows
                p.setPen(Qt.PenStyle.NoPen)
                off_dot = QColor(255, 255, 255, 28) if self.overlay_mode else QColor("#222222")
                for c in range(cols):
                    idx = min(63, int(c * (64 / cols)))
                    n = int(v[idx] * rows)
                    pk = int(self.peaks[idx] * rows)
                    for r in range(rows):
                        on = r < n
                        is_peak = (r == pk and pk > 0)
                        cx = int(28 + c * dx + dx / 2)
                        cy_dot = int(top + (rows - 1 - r) * dy + dy / 2)
                        if on or is_peak:
                            col = QColor(RED if (is_peak or c % 8 == 0 or r >= rows - 2) else WHITE)
                            if is_peak or r >= rows - 3:
                                glow = QColor(col)
                                glow.setAlpha(65)
                                p.setBrush(QBrush(glow))
                                p.drawEllipse(QPoint(cx, cy_dot), 6, 6)
                            p.setBrush(QBrush(col))
                            p.drawEllipse(QPoint(cx, cy_dot), 3, 3)
                        else:
                            p.setBrush(QBrush(off_dot))
                            p.drawEllipse(QPoint(cx, cy_dot), 1.8, 1.8)

            else:  # GLYPH
                v = self.fft(a, 64)
                bass = float(np.mean(v[:8]))
                mid = float(np.mean(v[8:32]))
                high = float(np.mean(v[32:]))
                cx, cy = w / 2.0, (top + bottom) / 2.0
                r_outer = max(20.0, min(w, bottom - top) * 0.42)
                r_inner = r_outer * 0.58
                track_bg = QColor(255, 255, 255, 28) if self.overlay_mode else QColor("#222222")

                def draw_glyph_arc(rect, start_deg, span_deg, val, color):
                    p.setPen(QPen(track_bg, 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    p.drawArc(rect, int(start_deg * 16), int(span_deg * 16))
                    if val > 0.03:
                        active_span = span_deg * min(1.0, val)
                        glow = QColor(color)
                        glow.setAlpha(int(60 + 80 * val))
                        p.setPen(QPen(glow, 15, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                        p.drawArc(rect, int(start_deg * 16), int(active_span * 16))
                        main_col = QColor(color)
                        main_col.setAlpha(int(120 + 135 * val))
                        p.setPen(QPen(main_col, 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                        p.drawArc(rect, int(start_deg * 16), int(active_span * 16))

                rect_mid = QRectF(cx - r_inner, cy - r_inner, r_inner * 2, r_inner * 2)
                draw_glyph_arc(rect_mid, 110, 320, mid, WHITE)
                rect_bass = QRectF(cx - r_outer, cy - r_outer, r_outer * 2, r_outer * 2)
                draw_glyph_arc(rect_bass, 125, 110, bass, RED)
                draw_glyph_arc(rect_bass, 25, 110, bass, RED)

                bar_w = max(60, w * 0.16)
                for side in (-1, 1):
                    bx1 = cx + side * (r_outer + 30)
                    bx2 = bx1 + side * bar_w
                    p.setPen(QPen(track_bg, 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    p.drawLine(QPoint(int(bx1), int(cy)), QPoint(int(bx2), int(cy)))
                    if high > 0.03:
                        bx_act = bx1 + side * bar_w * min(1.0, high)
                        p.setPen(QPen(QColor(241, 241, 239, 70), 14, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                        p.drawLine(QPoint(int(bx1), int(cy)), QPoint(int(bx_act), int(cy)))
                        p.setPen(QPen(QColor(WHITE), 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                        p.drawLine(QPoint(int(bx1), int(cy)), QPoint(int(bx_act), int(cy)))

            p.setPen(QColor("#AAAAAA" if self.overlay_mode else MUTED))
            p.setFont(QFont("Consolas", 8))
            if self.overlay_mode:
                pct = int(self.overlay_alpha / 255 * 100)
                hint = f"DRAG / RESIZE  •  CTRL+WHEEL OPACITY {pct}%  •  [W] WINDOW"
            else:
                src = "CUSTOM COVER" if self.custom_pixmap else ("AUTO TRACK COVER" if self.auto_pixmap else "DROP IMAGE OR [C]")
                hint = f"SYSTEM AUDIO  /  {src}"
            p.drawText(22, h - 14, hint)
            if w > 360:
                p.drawText(w - 115, h - 14, f"LEVEL  {int(lvl * 100):02d}%")

            if err:
                p.setPen(QColor(RED))
                p.drawText(22, 62, "AUDIO ERROR: " + err[:100])
        finally:
            p.end()


class App(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cap = Capture()
        self.media = MediaTracker()
        self.vis = Visual(self.cap, self.media)

        self.drag_pos = None
        self.resize_edges = ""
        self.resize_start_geom = None
        self.resize_start_pos = None

        self.window_geom = None
        self.overlay_pos = None
        self.overlay_size = None
        self._quitting = False
        self._loading_settings = False
        self._display_mode = "window"

        self.app_icon = create_app_icon()
        self.setWindowIcon(self.app_icon)
        self.setWindowTitle("Nothing Audio Visualizer")
        # Включаем поддержку прозрачности на уровне окна сразу при инициализации
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.resize(1040, 680)

        self.root = QFrame()
        self.root.setObjectName("MainFrame")
        self.root.setMouseTracking(True)
        self.lay = QVBoxLayout(self.root)
        self.lay.setContentsMargins(16, 10, 16, 12)
        self.lay.setSpacing(8)

        self.head_widget = QWidget()
        self.head_widget.setFixedHeight(32)
        self.head_widget.setMouseTracking(True)
        head = QHBoxLayout(self.head_widget)
        head.setContentsMargins(2, 0, 0, 4)
        head.setSpacing(6)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(self.app_icon.pixmap(18, 18))
        icon_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        head.addWidget(icon_lbl)
        head.addSpacing(4)

        title = QLabel("N O T H I N G   <span style='color:#E63946'>●</span>   AUDIO")
        title.setTextFormat(Qt.TextFormat.RichText)
        title.setStyleSheet("font-size:14px;font-weight:700;letter-spacing:1.5px;color:#F1F1EF;")
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        head.addWidget(title)

        head.addStretch()

        self.mode = QLabel("MODE / WINDOW")
        self.mode.setStyleSheet("color:#666;font:10px Consolas;margin-right:10px;")
        self.mode.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        head.addWidget(self.mode)

        self.btn_min = QPushButton("—")
        self.btn_min.setObjectName("WinBtn")
        self.btn_min.setToolTip("Свернуть")
        self.btn_min.setFixedSize(30, 26)
        self.btn_min.clicked.connect(self.showMinimized)
        head.addWidget(self.btn_min)

        self.btn_max = QPushButton("□")
        self.btn_max.setObjectName("WinBtn")
        self.btn_max.setToolTip("Развернуть / Восстановить")
        self.btn_max.setFixedSize(30, 26)
        self.btn_max.clicked.connect(self._toggle_maximize)
        head.addWidget(self.btn_max)

        self.btn_close = QPushButton("✕")
        self.btn_close.setObjectName("CloseBtn")
        self.btn_close.setToolTip("Свернуть в трей")
        self.btn_close.setFixedSize(30, 26)
        self.btn_close.clicked.connect(self.hide)
        head.addWidget(self.btn_close)

        self.lay.addWidget(self.head_widget)
        self.lay.addWidget(self.vis, 1)

        self.controls_1 = QWidget()
        row = QHBoxLayout(self.controls_1)
        row.setContentsMargins(0, 2, 0, 0)
        self.vbuttons = {}
        modes = [
            ("CIRCLE", "circle"),
            ("SPECTRUM", "spectrum"),
            ("WAVE", "wave"),
            ("DOT MATRIX", "dots"),
            ("GLYPH", "glyph"),
        ]
        for label, k in modes:
            b = QPushButton(label)
            b.setCheckable(True)
            b.clicked.connect(lambda _, m=k: self.set_visual(m))
            row.addWidget(b)
            self.vbuttons[k] = b
        self.vbuttons["circle"].setChecked(True)

        row.addSpacing(8)
        self.btn_cover = QPushButton("COVER [C]")
        self.btn_cover.clicked.connect(self.choose_cover)
        row.addWidget(self.btn_cover)

        self.btn_reset_cover = QPushButton("AUTO")
        self.btn_reset_cover.clicked.connect(self.reset_cover)
        row.addWidget(self.btn_reset_cover)

        row.addSpacing(8)
        row.addWidget(QLabel("SENS"))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(5, 45)
        self.slider.setValue(18)
        self.slider.setFixedWidth(90)
        self.slider.valueChanged.connect(self._on_sens_changed)
        row.addWidget(self.slider)

        row.addWidget(QLabel("OUT"))
        self.devices = QComboBox()
        self.devices.setMinimumWidth(160)
        row.addWidget(self.devices)
        self.lay.addWidget(self.controls_1)

        self.controls_2 = QWidget()
        row2 = QHBoxLayout(self.controls_2)
        row2.setContentsMargins(0, 0, 0, 0)
        row2.addWidget(QLabel("DISPLAY"))
        for label, m in [("ОКНО [W]", "window"), ("OVERLAY [O]", "overlay"), ("FULLSCREEN [F11]", "full")]:
            b = QPushButton(label)
            b.clicked.connect(lambda _, mode=m: self.display(mode))
            row2.addWidget(b)
        row2.addStretch()
        btn_tray = QPushButton("В ТРЕЙ")
        btn_tray.clicked.connect(self.hide)
        row2.addWidget(btn_tray)
        self.lay.addWidget(self.controls_2)

        self._apply_window_stylesheet(transparent=False)

        self.setCentralWidget(self.root)
        self._setup_tray()
        self.load_devices()
        self.load_settings()
        if self.window_geom and len(self.window_geom) == 4:
            self.setGeometry(*self.window_geom)
        self.cap.start(self.devices.currentText() if self.devices.count() else None)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.vis.update)
        self.timer.start(16)

        QShortcut(QKeySequence("F11"), self, activated=lambda: self.display("full"))
        QShortcut(QKeySequence("Escape"), self, activated=lambda: self.display("window"))
        QShortcut(QKeySequence("O"), self, activated=lambda: self.display("overlay"))
        QShortcut(QKeySequence("W"), self, activated=lambda: self.display("window"))
        QShortcut(QKeySequence("C"), self, activated=self.choose_cover)
        QShortcut(QKeySequence("1"), self, activated=lambda: self.set_visual("circle"))
        QShortcut(QKeySequence("2"), self, activated=lambda: self.set_visual("spectrum"))
        QShortcut(QKeySequence("3"), self, activated=lambda: self.set_visual("wave"))
        QShortcut(QKeySequence("4"), self, activated=lambda: self.set_visual("dots"))
        QShortcut(QKeySequence("5"), self, activated=lambda: self.set_visual("glyph"))

    def _apply_window_stylesheet(self, transparent: bool):
        frame_bg = "transparent" if transparent else "#080808"
        frame_border = "none" if transparent else "1px solid #262626"
        self.root.setStyleSheet(
            f"#MainFrame {{ background: {frame_bg}; border: {frame_border}; color: #eee; }}"
            " QPushButton { background: #141414; color: #eee; border: 1px solid #2D2D2D; border-radius: 4px; padding: 8px 10px; font-size: 10px; font-weight: 600; }"
            " QPushButton:hover { border: 1px solid #E63946; }"
            " QPushButton:checked { border: 1px solid #E63946; background: #29181A; color: #fff; }"
            " QPushButton#WinBtn { background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 0; font-family: 'Consolas'; font-size: 12px; color: #888; }"
            " QPushButton#WinBtn:hover { background: #1A1A1A; border: 1px solid #333; color: #F1F1EF; }"
            " QPushButton#CloseBtn { background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 0; font-family: 'Consolas'; font-size: 12px; color: #888; }"
            " QPushButton#CloseBtn:hover { background: #E63946; border: 1px solid #E63946; color: #fff; }"
            " QComboBox { background: #141414; color: #eee; border: 1px solid #2D2D2D; border-radius: 4px; padding: 6px; }"
            " QComboBox::drop-down { border: none; }"
            " QComboBox QAbstractItemView { background: #141414; color: #eee; selection-background-color: #E63946; border: 1px solid #333; }"
            " QSlider::groove:horizontal { height: 3px; background: #2D2D2D; }"
            " QSlider::handle:horizontal { background: #E63946; width: 12px; height: 12px; border-radius: 6px; margin: -5px 0; }"
            " QLabel { color: #999; font-size: 11px; }"
        )

    def _toggle_maximize(self):
        if self.isMaximized():
            self.showNormal()
            self.btn_max.setText("□")
            self.mode.setText("MODE / WINDOW")
        else:
            self.showMaximized()
            self.btn_max.setText("❐")
            self.mode.setText("MODE / MAXIMIZED")

    def _setup_tray(self):
        self.tray = QSystemTrayIcon(self.app_icon, self)
        self.tray.setToolTip("Nothing Audio Visualizer")
        menu = QMenu()
        menu.setStyleSheet("QMenu{background:#141414;color:#eee;border:1px solid #333;} QMenu::item:selected{background:#E63946;}")

        act_show = QAction("Открыть окно", self)
        act_show.triggered.connect(lambda: self.display("window"))
        menu.addAction(act_show)

        act_ov = QAction("Режим Overlay", self)
        act_ov.triggered.connect(lambda: self.display("overlay"))
        menu.addAction(act_ov)

        menu.addSeparator()
        for label, k in [("Circle", "circle"), ("Spectrum", "spectrum"), ("Wave", "wave"), ("Dot Matrix", "dots"), ("Glyph", "glyph")]:
            a = QAction(label, self)
            a.triggered.connect(lambda _, m=k: self.set_visual(m))
            menu.addAction(a)

        menu.addSeparator()
        self.act_autostart = QAction("Запускать с Windows", self)
        self.act_autostart.setCheckable(True)
        self.act_autostart.setChecked(get_autostart_enabled())
        self.act_autostart.triggered.connect(set_autostart_enabled)
        menu.addAction(self.act_autostart)

        menu.addSeparator()
        act_exit = QAction("Выход", self)
        act_exit.triggered.connect(self.quit_app)
        menu.addAction(act_exit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda r: self.display("window") if r == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray.show()

    def _on_sens_changed(self, val):
        self.vis.sens = val / 10.0
        self.save_settings()

    def choose_cover(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите картинку для круга",
            os.path.expanduser("~"),
            "Images (*.png *.jpg *.jpeg *.webp *.bmp)",
            options=QFileDialog.Option.DontUseNativeDialog
        )
        if path:
            self.vis.set_custom_image(path)
            self.set_visual("circle")
            self.save_settings()

    def reset_cover(self):
        self.vis.set_custom_image(None)
        self.save_settings()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for url in e.mimeData().urls():
            path = url.toLocalFile()
            if path.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp")):
                self.vis.set_custom_image(path)
                self.set_visual("circle")
                self.save_settings()
                break

    def load_devices(self):
        try:
            speakers = sc.all_speakers()
            for s in speakers:
                self.devices.addItem(s.name)
            d = sc.default_speaker()
            if d:
                i = self.devices.findText(d.name)
                if i >= 0:
                    self.devices.setCurrentIndex(i)
            self.devices.currentIndexChanged.connect(lambda _: self.cap.start(self.devices.currentText()))
        except Exception:
            self.devices.addItem("Default output")

    def set_visual(self, m):
        if m not in self.vbuttons:
            m = "circle"
        self.vis.kind = m
        for k, b in self.vbuttons.items():
            b.setChecked(k == m)
        self.save_settings()

    def display(self, m):
        self.unsetCursor()
        self._display_mode = m
        if m == "window":
            self.vis.overlay_mode = False
            self._apply_window_stylesheet(transparent=False)
            self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
            self.head_widget.show()
            self.controls_1.show()
            self.controls_2.show()
            self.lay.setContentsMargins(16, 10, 16, 12)
            self.showNormal()
            self.btn_max.setText("□")
            if self.window_geom and len(self.window_geom) == 4:
                self.setGeometry(*self.window_geom)
            else:
                self.resize(1040, 680)
            self.mode.setText("MODE / WINDOW")
        elif m == "overlay":
            self.vis.overlay_mode = True
            self._apply_window_stylesheet(transparent=True)
            self.setWindowFlags(
                Qt.WindowType.Window
                | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
            )
            self.head_widget.hide()
            self.controls_1.hide()
            self.controls_2.hide()
            self.lay.setContentsMargins(0, 0, 0, 0)
            self.showNormal()
            g = QApplication.primaryScreen().availableGeometry()
            if self.overlay_size:
                self.resize(self.overlay_size[0], self.overlay_size[1])
            elif self.vis.kind == "circle":
                self.resize(340, 340)
            else:
                self.resize(min(720, g.width() - 60), 220)

            if self.overlay_pos:
                self.move(self.overlay_pos[0], self.overlay_pos[1])
            else:
                self.move(g.x() + (g.width() - self.width()) // 2, g.y() + 40)
        else:
            self.vis.overlay_mode = False
            self._apply_window_stylesheet(transparent=False)
            self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
            self.head_widget.hide()
            self.controls_1.hide()
            self.controls_2.hide()
            self.lay.setContentsMargins(0, 0, 0, 0)
            self.showFullScreen()
        self.show()
        self.activateWindow()
        self.vis.update()

    def save_settings(self):
        if self._loading_settings:
            return
        data = {
            "kind": self.vis.kind,
            "sens": self.slider.value(),
            "custom_cover": self.vis.custom_path,
            "window_geom": self.window_geom,
            "overlay_pos": self.overlay_pos,
            "overlay_size": self.overlay_size,
            "overlay_alpha": self.vis.overlay_alpha,
        }
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def load_settings(self):
        if not os.path.exists(CONFIG_PATH):
            return
        self._loading_settings = True
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if "sens" in data:
                self.slider.setValue(int(data["sens"]))
            if data.get("custom_cover"):
                self.vis.set_custom_image(data["custom_cover"])
            if data.get("kind"):
                self.set_visual(data["kind"])
            if data.get("window_geom"):
                self.window_geom = data["window_geom"]
            if data.get("overlay_pos"):
                self.overlay_pos = data["overlay_pos"]
            if data.get("overlay_size"):
                self.overlay_size = data["overlay_size"]
            if "overlay_alpha" in data:
                self.vis.overlay_alpha = max(30, min(255, int(data["overlay_alpha"])))
        except Exception:
            pass
        finally:
            self._loading_settings = False

    def wheelEvent(self, e):
        if self.vis.overlay_mode and (e.modifiers() & Qt.KeyboardModifier.ControlModifier):
            step = 12 if e.angleDelta().y() > 0 else -12
            self.vis.overlay_alpha = max(30, min(250, self.vis.overlay_alpha + step))
            self.vis.update()
            self.save_settings()
            e.accept()

    def _detect_edges(self, pos: QPoint) -> str:
        if self._display_mode == "full" or self.isMaximized():
            return ""
        edges = ""
        if pos.y() <= RESIZE_MARGIN:
            edges += "T"
        elif pos.y() >= self.height() - RESIZE_MARGIN:
            edges += "B"
        if pos.x() <= RESIZE_MARGIN:
            edges += "L"
        elif pos.x() >= self.width() - RESIZE_MARGIN:
            edges += "R"
        return edges

    def _update_cursor_for_edges(self, edges: str):
        mapping = {
            "T": Qt.CursorShape.SizeVerCursor,
            "B": Qt.CursorShape.SizeVerCursor,
            "L": Qt.CursorShape.SizeHorCursor,
            "R": Qt.CursorShape.SizeHorCursor,
            "TL": Qt.CursorShape.SizeFDiagCursor,
            "BR": Qt.CursorShape.SizeFDiagCursor,
            "TR": Qt.CursorShape.SizeBDiagCursor,
            "BL": Qt.CursorShape.SizeBDiagCursor,
        }
        if edges in mapping:
            self.setCursor(mapping[edges])
        else:
            self.unsetCursor()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._display_mode == "window":
            if e.position().y() <= 46:
                self._toggle_maximize()
                e.accept()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._display_mode != "full":
            local_pos = e.position().toPoint()
            edges = self._detect_edges(local_pos)
            if edges:
                self.resize_edges = edges
                self.resize_start_geom = QRect(self.geometry())
                self.resize_start_pos = e.globalPosition().toPoint()
                e.accept()
            elif self.vis.overlay_mode or local_pos.y() <= 46:
                if not self.isMaximized():
                    self.drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
                e.accept()

    def mouseMoveEvent(self, e):
        if self._display_mode == "full":
            return

        if self.resize_edges and self.resize_start_geom is not None:
            delta = e.globalPosition().toPoint() - self.resize_start_pos
            g = QRect(self.resize_start_geom)
            min_w, min_h = (200, 150) if self.vis.overlay_mode else (560, 360)

            if "L" in self.resize_edges:
                g.setLeft(min(g.right() - min_w + 1, g.left() + delta.x()))
            if "R" in self.resize_edges:
                g.setWidth(max(min_w, g.width() + delta.x()))
            if "T" in self.resize_edges:
                g.setTop(min(g.bottom() - min_h + 1, g.top() + delta.y()))
            if "B" in self.resize_edges:
                g.setHeight(max(min_h, g.height() + delta.y()))

            self.setGeometry(g)
            if self.vis.overlay_mode:
                self.overlay_pos = [g.x(), g.y()]
                self.overlay_size = [g.width(), g.height()]
            else:
                self.window_geom = [g.x(), g.y(), g.width(), g.height()]
            e.accept()
            return

        if self.drag_pos is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            new_pos = e.globalPosition().toPoint() - self.drag_pos
            self.move(new_pos)
            if self.vis.overlay_mode:
                self.overlay_pos = [new_pos.x(), new_pos.y()]
            else:
                g = self.geometry()
                self.window_geom = [g.x(), g.y(), g.width(), g.height()]
            e.accept()
            return

        edges = self._detect_edges(e.position().toPoint())
        self._update_cursor_for_edges(edges)

    def mouseReleaseEvent(self, e):
        if self.resize_edges or self.drag_pos is not None:
            self.resize_edges = ""
            self.resize_start_geom = None
            self.resize_start_pos = None
            self.drag_pos = None
            self.save_settings()

    def quit_app(self):
        self._quitting = True
        self.save_settings()
        self.tray.hide()
        self.media.running = False
        self.cap.stop()
        QApplication.quit()

    def closeEvent(self, e):
        if self._quitting:
            e.accept()
        else:
            e.ignore()
            self.hide()


if __name__ == "__main__":
    def log_step(msg):
        with open(BOOT_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(msg + "\n")

    try:
        with open(BOOT_LOG_PATH, "w", encoding="utf-8") as f:
            f.write("1. Start\n")
        app = QApplication(sys.argv)
        log_step("2. QApplication created")
        app.setQuitOnLastWindowClosed(False)
        win = App()
        log_step("3. App window created")
        win.show()
        log_step("4. Entering event loop")
        sys.exit(app.exec())
    except Exception:
        err_text = traceback.format_exc()
        log_step("ERROR:\n" + err_text)
        if sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(0, err_text, "NothingAudio Crash", 0x10)