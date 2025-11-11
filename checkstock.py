# stock_watcher.py
import sys
import time
import threading
import traceback
import requests
from datetime import datetime

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication, QWidget, QGridLayout, QLabel, QLineEdit,
    QPushButton, QDoubleSpinBox, QPlainTextEdit, QTableWidget,
    QTableWidgetItem, QHeaderView, QSpinBox
)
from qt_material import apply_stylesheet

HITS_FILE = "hits.txt"


def parse_exclude_ids(text: str) -> set[int]:
    ids = set()
    if not text:
        return ids
    for part in text.split(","):
        s = part.strip()
        if not s or s == "0":
            continue
        try:
            ids.add(int(s))
        except ValueError:
            pass
    return ids


class WatchWorker(QThread):
    current_signal = pyqtSignal(list)  # [{id,name,amount,price,price_display}]
    hit_signal = pyqtSignal(dict)      # {'ts','id','name','amount','price_display'}
    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal(str)

    def __init__(self, domain: str, api_key: str, delay: float,
                 exclude_cat_ids: set[int], min_amount: int, max_price: float):
        super().__init__()
        self.domain = domain.strip()
        self.api_key = api_key.strip()
        self.delay = float(delay)
        self.exclude_cat_ids = exclude_cat_ids or set()
        self.min_amount = int(min_amount if min_amount is not None else 1)
        self.max_price = float(max_price if max_price is not None else 0.0)
        self._stop_flag = threading.Event()
        self.session = None
        self.last_amount_by_id = {}  # id -> last_amount

    def stop(self):
        self._stop_flag.set()

    def _fetch_once(self):
        if not self.session:
            self.session = requests.Session()

        url = f"https://{self.domain}/api/products.php"
        params = {"api_key": self.api_key}

        try:
            resp = self.session.get(url, params=params, timeout=(5, 15))
        except Exception as e:
            self.log_signal.emit(f"[ERR] Network: {e}")
            return []

        try:
            data = resp.json()
        except Exception:
            self.log_signal.emit(f"[ERR] Non-JSON (HTTP {resp.status_code})")
            return []

        if str(data.get("status", "")).lower() != "success":
            self.log_signal.emit(f"[WARN] {data.get('msg','unknown')}")
            return []

        result = []
        cats = data.get("categories", [])
        if isinstance(cats, list):
            for cat in cats:
                try:
                    cat_id_val = int(str(cat.get("id", "0")).strip() or "0")
                except Exception:
                    cat_id_val = 0
                if cat_id_val in self.exclude_cat_ids:
                    continue

                products = cat.get("products", [])
                if not isinstance(products, list):
                    continue
                for p in products:
                    # amount
                    try:
                        amount = int(str(p.get("amount", 0)))
                    except Exception:
                        continue

                    # price
                    raw_price = p.get("price", 0)
                    try:
                        price_val = float(str(raw_price).replace(",", "").strip())
                    except Exception:
                        price_val = 0.0

                    pid = str(p.get("id", "")).strip()
                    name = str(p.get("name", "")).strip()

                    # Rising-edge: từ < min_amount -> >= min_amount, đồng thời price <= max_price (nếu max_price > 0)
                    prev = self.last_amount_by_id.get(pid, 0)
                    self.last_amount_by_id[pid] = amount

                    price_ok = True
                    if self.max_price > 0:
                        price_ok = price_val <= self.max_price

                    if prev < self.min_amount and amount >= self.min_amount and price_ok:
                        event = {
                            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            "id": pid,
                            "name": name,
                            "amount": amount,
                            "price_display": str(raw_price),
                        }
                        self.hit_signal.emit(event)
                        try:
                            with open(HITS_FILE, "a", encoding="utf-8") as f:
                                f.write(f'{event["ts"]}\t{pid}\t{name}\t{amount}\t{event["price_display"]}\n')
                        except Exception:
                            pass

                    # Current table: lọc amount & max price
                    if amount >= self.min_amount and price_ok:
                        result.append({
                            "id": pid,
                            "name": name,
                            "amount": amount,
                            "price": price_val,
                            "price_display": str(raw_price),
                        })

        # Sort current ascending by price
        result.sort(key=lambda x: x["price"])
        return result

    def run(self):
        try:
            while not self._stop_flag.is_set():
                current_list = self._fetch_once()
                self.current_signal.emit(current_list)
                if self.delay <= 0:
                    time.sleep(0.001)
                else:
                    end = time.time() + self.delay
                    while time.time() < end and not self._stop_flag.is_set():
                        time.sleep(min(0.02, self.delay))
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


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Stock Watcher (PyQt6 + qt-material) — rising-edge hits")
        self.worker = None
        self._hits_memory_limit = 200

        grid = QGridLayout(self)
        row = 0

        grid.addWidget(QLabel("domain (không có https://):"), row, 0)
        self.domain_edit = QLineEdit()
        self.domain_edit.setPlaceholderText("vd: tongkhoclone.com")
        grid.addWidget(self.domain_edit, row, 1)

        row += 1
        grid.addWidget(QLabel("api_key:"), row, 0)
        self.api_key_edit = QLineEdit()
        grid.addWidget(self.api_key_edit, row, 1)

        row += 1
        grid.addWidget(QLabel("delay (giây, cho phép 0):"), row, 0)
        self.delay_spin = QDoubleSpinBox()
        self.delay_spin.setDecimals(3)
        self.delay_spin.setRange(0.0, 9999.0)
        self.delay_spin.setSingleStep(0.001)
        self.delay_spin.setValue(0.001)
        grid.addWidget(self.delay_spin, row, 1)

        row += 1
        grid.addWidget(QLabel("Exclude Category IDs (53,66 — 0/trống = không loại):"), row, 0)
        self.exclude_edit = QLineEdit()
        grid.addWidget(self.exclude_edit, row, 1)

        row += 1
        grid.addWidget(QLabel("Min Amount (>=):"), row, 0)
        self.min_amount_spin = QSpinBox()
        self.min_amount_spin.setRange(0, 1_000_000_000)
        self.min_amount_spin.setValue(1)
        grid.addWidget(self.min_amount_spin, row, 1)

        row += 1
        grid.addWidget(QLabel("Max Price (<=):"), row, 0)
        self.max_price_spin = QDoubleSpinBox()
        self.max_price_spin.setRange(0.0, 1_000_000_000.0)
        self.max_price_spin.setDecimals(2)
        self.max_price_spin.setValue(0.0)  # 0 = không giới hạn
        grid.addWidget(self.max_price_spin, row, 1)

        row += 1
        self.start_btn = QPushButton("Start")
        self.start_btn.clicked.connect(self.on_start_stop)
        grid.addWidget(self.start_btn, row, 0, 1, 2)

        # Current table
        row += 1
        grid.addWidget(QLabel("Current (filtered by Min Amount & Max Price):"), row, 0, 1, 2)

        row += 1
        self.current_table = QTableWidget(0, 4)
        self.current_table.setHorizontalHeaderLabels(["ID", "Name", "Amount", "Price"])
        self.current_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.current_table.verticalHeader().setVisible(False)
        self.current_table.setEditTriggers(self.current_table.EditTrigger.NoEditTriggers)
        self.current_table.setSelectionBehavior(self.current_table.SelectionBehavior.SelectRows)
        grid.addWidget(self.current_table, row, 0, 1, 2)

        # Recent Hits table
        row += 1
        grid.addWidget(QLabel("Recent Hits (rising-edge when stock appears):"), row, 0, 1, 2)

        row += 1
        self.hits_table = QTableWidget(0, 5)
        self.hits_table.setHorizontalHeaderLabels(["Time", "ID", "Name", "Amount", "Price"])
        self.hits_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.hits_table.verticalHeader().setVisible(False)
        self.hits_table.setEditTriggers(self.hits_table.EditTrigger.NoEditTriggers)
        self.hits_table.setSelectionBehavior(self.hits_table.SelectionBehavior.SelectRows)
        grid.addWidget(self.hits_table, row, 0, 1, 2)

        # Short log
        row += 1
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5)
        grid.addWidget(self.log, row, 0, 1, 2)

        self.resize(980, 760)

    def on_start_stop(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.start_btn.setEnabled(False)
            self.start_btn.setText("Stopping...")
            self.start_btn.setStyleSheet("background-color: grey; color: white;")
            return

        domain = self.domain_edit.text().strip()
        api_key = self.api_key_edit.text().strip()
        delay = self.delay_spin.value()
        exclude_ids = parse_exclude_ids(self.exclude_edit.text())
        min_amount = self.min_amount_spin.value()
        max_price = self.max_price_spin.value()

        if not domain or not api_key:
            self.append_log("[ERR] Vui lòng nhập domain và api_key")
            return

        self.update_current([])
        self.hits_table.setRowCount(0)

        self.worker = WatchWorker(domain, api_key, delay, exclude_ids, min_amount, max_price)
        self.worker.current_signal.connect(self.update_current)
        self.worker.hit_signal.connect(self.on_hit)
        self.worker.log_signal.connect(self.append_log)
        self.worker.finished_signal.connect(self.on_finished)
        self.worker.start()

        self.start_btn.setText("Stop")
        self.start_btn.setEnabled(True)
        self.start_btn.setStyleSheet("background-color: red; color: white; font-weight: bold;")

    def update_current(self, items: list):
        self.current_table.setRowCount(len(items))
        for r, it in enumerate(items):
            self.current_table.setItem(r, 0, QTableWidgetItem(str(it.get("id", ""))))
            self.current_table.setItem(r, 1, QTableWidgetItem(str(it.get("name", ""))))
            self.current_table.setItem(r, 2, QTableWidgetItem(str(it.get("amount", ""))))
            price_text = str(it.get("price_display", it.get("price", "")))
            self.current_table.setItem(r, 3, QTableWidgetItem(price_text))

    def on_hit(self, event: dict):
        QApplication.beep()
        self.hits_table.insertRow(0)
        self.hits_table.setItem(0, 0, QTableWidgetItem(event.get("ts", "")))
        self.hits_table.setItem(0, 1, QTableWidgetItem(event.get("id", "")))
        self.hits_table.setItem(0, 2, QTableWidgetItem(event.get("name", "")))
        self.hits_table.setItem(0, 3, QTableWidgetItem(str(event.get("amount", ""))))
        self.hits_table.setItem(0, 4, QTableWidgetItem(str(event.get("price_display", ""))))
        if self.hits_table.rowCount() > 200:
            self.hits_table.removeRow(200)
        self.append_log(f'[HIT] {event.get("ts")} | {event.get("id")} | {event.get("name")} | '
                        f'amount={event.get("amount")} | price={event.get("price_display")}')

    def on_finished(self, reason: str):
        self.append_log(f"[DONE] {reason}")
        self.start_btn.setText("Start")
        self.start_btn.setEnabled(True)
        self.start_btn.setStyleSheet("")

    def append_log(self, text: str):
        self.log.appendPlainText(text)


def main():
    app = QApplication(sys.argv)
    apply_stylesheet(app, theme='dark_teal.xml')
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
