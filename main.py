import sys
import os
import time
import threading
import json
import traceback
import asyncio


import requests
from PyQt6.QtCore import QThread, pyqtSignal, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QApplication, QWidget, QGridLayout, QLabel, QLineEdit,
    QPushButton, QDoubleSpinBox, QSpinBox, QPlainTextEdit, QComboBox
)

from qt_material import apply_stylesheet
from dotenv import load_dotenv

# Telethon
from telethon import TelegramClient
from telethon.sessions import StringSession

RESULT_FILE = "result.txt"
CONFIG_FILE = "config.json"
DEFAULT_THEME = "dark_teal.xml"


def load_config():
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {
        "domain": "",
        "api_key": "",
        "id": "",
        "delay": 0.0,
        "total": 3,
        "theme": DEFAULT_THEME,
    }


def save_config(cfg: dict):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


class Worker(QThread):
    log_signal = pyqtSignal(str)
    success_signal = pyqtSignal(int)   # success_count update
    finished_signal = pyqtSignal(str)

    def __init__(self, domain, api_key, id_value, delay, total):
        super().__init__()
        self.domain = domain.strip()
        self.api_key = api_key.strip()
        self.id_value = str(id_value).strip()
        self.delay = float(delay)
        self.total = int(total)
        self._stop_flag = threading.Event()
        self.success_count = 0
        self.session = None

    def stop(self):
        self._stop_flag.set()

    def _post_once(self):
        if not self.session:
            self.session = requests.Session()

        url = f"https://{self.domain}/api/buy_product"
        data = {
            "action": "buyProduct",
            "id": self.id_value,
            "amount": "1",
            "coupon": "",
            "api_key": self.api_key,
        }

        try:
            resp = self.session.post(url, data=data, timeout=(5, 15))
        except Exception as e:
            self.log_signal.emit(f"[ERR] {e}")
            return

        try:
            obj = resp.json()
        except Exception:
            self.log_signal.emit(f"[ERR] Non-JSON (HTTP {resp.status_code})")
            return

        if str(obj.get("status", "")).lower() == "success":
            data_list = obj.get("data", [])
            if isinstance(data_list, list) and data_list:
                try:
                    with open(RESULT_FILE, "a", encoding="utf-8") as f:
                        for item in data_list:
                            line = str(item).strip()
                            if line:
                                f.write(line + "\n")
                        f.flush()
                except Exception as e:
                    self.log_signal.emit(f"[ERR] Write file: {e}")

            self.success_count += 1
            self.success_signal.emit(self.success_count)
            trans_id = obj.get("trans_id", "")
            self.log_signal.emit(f"[OK] success #{self.success_count} trans_id={trans_id}")
        else:
            self.log_signal.emit(f"[WARN] {obj.get('msg','unknown')}")

    def run(self):
        try:
            while not self._stop_flag.is_set():
                if self.total > 0 and self.success_count >= self.total:
                    self.finished_signal.emit("Reached total successes.")
                    break

                self._post_once()

                if self.delay <= 0:
                    # time.sleep(0.001)  # nhường CPU để UI mượt
                    pass
                else:
                    end_time = time.time() + self.delay
                    while time.time() < end_time and not self._stop_flag.is_set():
                        time.sleep(min(0.001, self.delay))
            else:
                self.finished_signal.emit("Stopped by user.")
        except Exception as e:
            self.log_signal.emit("[FATAL] " + "".join(traceback.format_exception(e)))
            self.finished_signal.emit("Crashed")
        finally:
            try:
                if self.session:
                    self.session.close()
            except Exception:
                pass


class TelegramSender(QThread):
    log_signal = pyqtSignal(str)
    done_signal = pyqtSignal(bool, str)  # success, message

    def __init__(self, path: str):
        super().__init__()
        self.path = path

    async def _async_send(self, api_id: int, api_hash: str, session_str: str, target, path: str):
        # Dùng async context để Telethon tự quản lý kết nối/đăng nhập
        async with TelegramClient(StringSession(session_str), api_id, api_hash) as client:
            self.log_signal.emit("[INFO] Đang gửi result.txt lên Telegram...")
            await client.send_file(target, path, caption="result.txt")

    def run(self):
        load_dotenv(override=True)
        api_id = os.getenv("TG_API_ID")
        api_hash = os.getenv("TG_API_HASH")
        session_str = os.getenv("TG_SESSION")
        target_env = os.getenv("TG_TARGET_ID")

        if not api_id or not api_hash or not session_str or not target_env:
            self.done_signal.emit(False, "[ERR] Thiếu TG_API_ID / TG_API_HASH / TG_SESSION / TG_TARGET_ID trong .env")
            return

        # Ép kiểu API_ID
        try:
            api_id = int(api_id)
        except Exception:
            self.done_signal.emit(False, "[ERR] TG_API_ID phải là số nguyên")
            return

        # Chuẩn hóa target: nếu là số -> int, nếu là @username -> giữ str
        target = target_env.strip()
        if target.lstrip("-").isdigit():
            try:
                target = int(target)
            except Exception:
                pass  # cứ để string nếu không ép được, Telethon vẫn xử lý được

        if not os.path.exists(self.path):
            self.done_signal.emit(False, "[ERR] result.txt không tồn tại")
            return

        try:
            # Windows cần policy Selector để tương thích nhiều thư viện
            if sys.platform.startswith("win"):
                try:
                    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
                except Exception:
                    pass

            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            try:
                loop.run_until_complete(
                    self._async_send(api_id, api_hash, session_str, target, self.path)
                )
            finally:
                try:
                    loop.run_until_complete(asyncio.sleep(0))  # dọn sạch task pending (nếu có)
                except Exception:
                    pass
                loop.close()

            # Gửi OK -> xóa file
            try:
                os.remove(self.path)
                self.log_signal.emit("[OK] Đã gửi và xóa result.txt")
                self.done_signal.emit(True, "Sent & deleted")
            except Exception as e:
                self.done_signal.emit(True, f"[WARN] Gửi thành công nhưng xóa file lỗi: {e}")
        except Exception as e:
            self.done_signal.emit(False, f"[ERR] Telethon: {e}")


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Buyer Tool (PyQt6 + qt-material)")
        self.worker = None
        self.cfg = load_config()

        grid = QGridLayout(self)
        row = 0

        grid.addWidget(QLabel("domain (không có https://):"), row, 0)
        self.domain_edit = QLineEdit(self.cfg.get("domain", ""))
        self.domain_edit.setPlaceholderText("vd: api.example.com")
        grid.addWidget(self.domain_edit, row, 1)

        row += 1
        grid.addWidget(QLabel("api_key:"), row, 0)
        self.api_key_edit = QLineEdit(self.cfg.get("api_key", ""))
        grid.addWidget(self.api_key_edit, row, 1)

        row += 1
        grid.addWidget(QLabel("id:"), row, 0)
        self.id_edit = QLineEdit(self.cfg.get("id", ""))
        grid.addWidget(self.id_edit, row, 1)

        row += 1
        grid.addWidget(QLabel("delay (giây, có thể 0):"), row, 0)
        self.delay_spin = QDoubleSpinBox()
        self.delay_spin.setDecimals(3)
        self.delay_spin.setRange(0.0, 9999.0)
        self.delay_spin.setSingleStep(0.05)
        self.delay_spin.setValue(float(self.cfg.get("delay", 0.0)))
        grid.addWidget(self.delay_spin, row, 1)

        row += 1
        grid.addWidget(QLabel("total (0 = vô hạn):"), row, 0)
        self.total_spin = QSpinBox()
        self.total_spin.setRange(0, 1_000_000_000)
        self.total_spin.setValue(int(self.cfg.get("total", 3)))
        grid.addWidget(self.total_spin, row, 1)

        row += 1
        self.start_btn = QPushButton("Start")
        self.start_btn.clicked.connect(self.on_start_stop)
        grid.addWidget(self.start_btn, row, 0)

        self.open_btn = QPushButton("Open")
        self.open_btn.clicked.connect(self.on_open)
        grid.addWidget(self.open_btn, row, 1)

        row += 1
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(self.on_clear)
        grid.addWidget(self.clear_btn, row, 0)

        # Nút gửi Telegram
        self.send_tg_btn = QPushButton("Send Telegram")
        self.send_tg_btn.clicked.connect(self.on_send_telegram)
        grid.addWidget(self.send_tg_btn, row, 1)

        row += 1
        # Success chỉ — không có error counter
        self.success_label = QLabel("Success: 0")
        grid.addWidget(self.success_label, row, 0, 1, 2)

        row += 1
        # Log: chỉ giữ 5 dòng
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5)
        grid.addWidget(self.log, row, 0, 1, 2)

        # Theme selector (lưu vào config)
        row += 1
        grid.addWidget(QLabel("Theme (qt-material):"), row, 0)
        self.theme_combo = QComboBox()
        themes = [
            "dark_teal.xml", "dark_amber.xml", "dark_cyan.xml",
            "light_blue.xml", "light_cyan_500.xml", "light_purple.xml"
        ]
        self.theme_combo.addItems(themes)
        current_theme = self.cfg.get("theme", DEFAULT_THEME)
        if current_theme in themes:
            self.theme_combo.setCurrentText(current_theme)
        self.theme_combo.currentTextChanged.connect(self.on_theme_change)
        grid.addWidget(self.theme_combo, row, 1)

        # Auto-save khi người dùng sửa input
        self.domain_edit.editingFinished.connect(self.save_inputs)
        self.api_key_edit.editingFinished.connect(self.save_inputs)
        self.id_edit.editingFinished.connect(self.save_inputs)
        self.delay_spin.editingFinished.connect(self.save_inputs)
        self.total_spin.editingFinished.connect(self.save_inputs)

        self.resize(720, 460)

    # ---- Config helpers ----
    def gather_inputs(self):
        return {
            "domain": self.domain_edit.text().strip(),
            "api_key": self.api_key_edit.text().strip(),
            "id": self.id_edit.text().strip(),
            "delay": float(self.delay_spin.value()),
            "total": int(self.total_spin.value()),
            "theme": self.theme_combo.currentText(),
        }

    def save_inputs(self):
        save_config(self.gather_inputs())

    def on_theme_change(self, theme_name: str):
        cfg = self.gather_inputs()
        cfg["theme"] = theme_name
        save_config(cfg)
        self.append_log(f"[INFO] Saved theme '{theme_name}'. Restart app to apply.")

    # ---- UI actions ----
    def on_start_stop(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.start_btn.setEnabled(False)
            self.start_btn.setText("Stopping...")
            self.start_btn.setStyleSheet("background-color: green; color: white;")
            return

        domain = self.domain_edit.text().strip()
        api_key = self.api_key_edit.text().strip()
        id_value = self.id_edit.text().strip()
        delay = self.delay_spin.value()
        total = self.total_spin.value()

        if not domain or not api_key or not id_value:
            self.append_log("[ERR] Vui lòng nhập domain, api_key, id")
            return

        self.save_inputs()

        self.success_label.setText("Success: 0")
        self.worker = Worker(domain, api_key, id_value, delay, total)
        self.worker.log_signal.connect(self.append_log)
        self.worker.success_signal.connect(self.update_success)
        self.worker.finished_signal.connect(self.on_worker_finished)
        self.worker.start()
        self.start_btn.setText("Stop")
        self.start_btn.setStyleSheet("background-color: red; color: white; font-weight: bold;")
        self.start_btn.setEnabled(True)

    def update_success(self, cnt: int):
        self.success_label.setText(f"Success: {cnt}")

    def on_worker_finished(self, reason: str):
        self.append_log(f"[DONE] {reason}")
        self.start_btn.setText("Start")
        self.start_btn.setStyleSheet("background-color: green; color: white;")
        self.start_btn.setEnabled(True)

    def append_log(self, text: str):
        self.log.appendPlainText(text)

    def on_open(self):
        path = os.path.abspath(RESULT_FILE)
        if not os.path.exists(path):
            open(path, "a", encoding="utf-8").close()
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def on_clear(self):
        try:
            if os.path.exists(RESULT_FILE):
                os.remove(RESULT_FILE)
                self.append_log("[OK] Cleared result.txt")
            else:
                self.append_log("[INFO] result.txt not found")
        except Exception as e:
            self.append_log(f"[ERR] Clear failed: {e}")

    def on_send_telegram(self):
        path = os.path.abspath(RESULT_FILE)
        if not os.path.exists(path):
            self.append_log("[ERR] result.txt không tồn tại để gửi")
            return

        self.send_tg_btn.setEnabled(False)
        self.append_log("[INFO] Bắt đầu gửi lên Telegram...")
        self.sender_thread = TelegramSender(path)
        self.sender_thread.log_signal.connect(self.append_log)
        self.sender_thread.done_signal.connect(self.on_tg_done)
        self.sender_thread.start()

    def on_tg_done(self, success: bool, message: str):
        self.append_log(message)
        self.send_tg_btn.setEnabled(True)


def main():
    app = QApplication(sys.argv)
    cfg = load_config()
    theme = cfg.get("theme", DEFAULT_THEME)
    try:
        apply_stylesheet(app, theme=theme)
    except Exception:
        apply_stylesheet(app, theme=DEFAULT_THEME)

    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
