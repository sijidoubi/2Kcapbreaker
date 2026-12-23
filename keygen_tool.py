# -*- coding: utf-8 -*-
"""
作者专用：离线一机一码发码器（含 5 人名额台账）
【重要】本工具与 owner_private_key.json 仅限作者自己电脑保存，绝不要发给他人！
"""
import os
import sys
import json
from datetime import date, datetime, timedelta
from PySide6 import QtCore, QtGui, QtWidgets

import license_mgr as licmgr


def owner_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    base = os.path.dirname(os.path.abspath(__file__))
    cand = os.path.join(base, "owner_tools")
    return cand if os.path.isdir(cand) else base


KEY_FILE = os.path.join(owner_dir(), "owner_private_key.json")
RECORDS_FILE = os.path.join(owner_dir(), "issued_records.json")

KEYGEN_QSS = """
QMainWindow, QWidget { background-color: #11141c; color: #e6eaf2; font-family: "Microsoft YaHei UI", sans-serif; font-size: 13px; }
QFrame.Card { background-color: #191f2c; border: 1px solid #283146; border-radius: 10px; }
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {
    background-color: #0e121a; border: 1px solid #334155; border-radius: 6px; padding: 6px 8px; color: #f1f5f9;
}
QPushButton { background-color: #252e42; border: 1px solid #37435c; border-radius: 7px; padding: 7px 14px; color: #f1f5f9; font-weight: 600; }
QPushButton:hover { background-color: #323e57; }
QPushButton.Primary { background-color: #2563eb; border-color: #3b82f6; }
QPushButton.Primary:hover { background-color: #1d4ed8; }
QPushButton.Success { background-color: #16a34a; border-color: #22c55e; }
QPushButton.Success:hover { background-color: #15803d; }
QPushButton.Danger { background-color: #dc2626; border-color: #ef4444; }
QTableWidget { background-color: #141925; border: 1px solid #283146; gridline-color: #232b3e; }
QHeaderView::section { background-color: #1e2638; color: #cbd5e1; border: none; padding: 6px; font-weight: 700; }
"""


class KeygenWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("投篮节奏提示器 · 作者专用离线发码器 (Ed25519)")
        self.resize(920, 620)
        self.seed = None
        self.pub_hex = ""
        self.records = []
        self.max_seats = 5

        self._load_private_key()
        self._load_records()
        self._build_ui()
        self._refresh_table()

    def _load_private_key(self):
        if not os.path.exists(KEY_FILE):
            QtWidgets.QMessageBox.critical(
                self, "缺少私钥文件",
                f"未找到作者私钥文件：\n{KEY_FILE}\n\n请确保发码器与 owner_private_key.json 在同一目录下。",
            )
            sys.exit(1)
        data = json.load(open(KEY_FILE, encoding="utf-8"))
        self.seed = bytes.fromhex(data["private_seed_hex"])
        self.pub_hex = data["public_key_hex"]

    def _load_records(self):
        if os.path.exists(RECORDS_FILE):
            try:
                d = json.load(open(RECORDS_FILE, encoding="utf-8"))
                self.max_seats = int(d.get("max_seats", 5))
                self.records = list(d.get("records", []))
                return
            except Exception:
                pass
        self.max_seats = 5
        self.records = []

    def _save_records(self):
        with open(RECORDS_FILE, "w", encoding="utf-8") as f:
            json.dump({"max_seats": self.max_seats, "records": self.records}, f, ensure_ascii=False, indent=2)

    def _build_ui(self):
        root = QtWidgets.QWidget()
        self.setCentralWidget(root)
        lay = QtWidgets.QVBoxLayout(root)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)

        # 顶栏
        top = QtWidgets.QHBoxLayout()
        t = QtWidgets.QLabel("离线一机一码发码器（仅限作者自用，严禁外发）")
        t.setStyleSheet("font-size: 17px; font-weight: 700; color: #f59e0b;")
        top.addWidget(t)
        top.addStretch()
        top.addWidget(QtWidgets.QLabel("名额上限："))
        self.sp_quota = QtWidgets.QSpinBox()
        self.sp_quota.setRange(1, 500)
        self.sp_quota.setValue(self.max_seats)
        self.sp_quota.setSuffix(" 人")
        self.sp_quota.valueChanged.connect(self._on_quota_changed)
        top.addWidget(self.sp_quota)
        self.lbl_quota = QtWidgets.QLabel("")
        self.lbl_quota.setStyleSheet("font-size: 14px; font-weight: 700; color: #38bdf8; padding-left: 8px;")
        top.addWidget(self.lbl_quota)
        lay.addLayout(top)

        # 发码卡片
        card = QtWidgets.QFrame()
        card.setProperty("class", "Card")
        cl = QtWidgets.QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(10)

        r1 = QtWidgets.QHBoxLayout()
        r1.addWidget(QtWidgets.QLabel("朋友机器码："))
        self.ed_mid = QtWidgets.QLineEdit()
        self.ed_mid.setPlaceholderText("粘贴 16 位机器码，例如 758B-31DB-A25D-79EF")
        self.ed_mid.setStyleSheet("font-family: Consolas, monospace; font-size: 14px;")
        r1.addWidget(self.ed_mid, 2)

        btn_my = QtWidgets.QPushButton("填入本机码")
        btn_my.clicked.connect(lambda: self.ed_mid.setText(licmgr.get_machine_id()))
        r1.addWidget(btn_my)

        r1.addWidget(QtWidgets.QLabel("备注名："))
        self.ed_note = QtWidgets.QLineEdit()
        self.ed_note.setPlaceholderText("如：朋友A / 本机")
        self.ed_note.setMaximumWidth(150)
        r1.addWidget(self.ed_note)

        r1.addWidget(QtWidgets.QLabel("有效期："))
        self.cmb_exp = QtWidgets.QComboBox()
        self.cmb_exp.addItem("永久有效", 0)
        self.cmb_exp.addItem("30 天", 30)
        self.cmb_exp.addItem("90 天", 90)
        self.cmb_exp.addItem("180 天", 180)
        self.cmb_exp.addItem("365 天", 365)
        r1.addWidget(self.cmb_exp)
        cl.addLayout(r1)

        r2 = QtWidgets.QHBoxLayout()
        btn_gen = QtWidgets.QPushButton("生成离线授权码")
        btn_gen.setProperty("class", "Success")
        btn_gen.clicked.connect(self._generate_license)
        btn_copy = QtWidgets.QPushButton("一键复制上方授权码")
        btn_copy.setProperty("class", "Primary")
        btn_copy.clicked.connect(self._copy_out)
        self.lbl_msg = QtWidgets.QLabel("")
        self.lbl_msg.setStyleSheet("color: #22c55e; font-weight: 600;")
        r2.addWidget(btn_gen)
        r2.addWidget(btn_copy)
        r2.addSpacing(8)
        r2.addWidget(self.lbl_msg, 1)
        cl.addLayout(r2)

        self.ed_out = QtWidgets.QPlainTextEdit()
        self.ed_out.setReadOnly(True)
        self.ed_out.setFixedHeight(64)
        self.ed_out.setPlaceholderText("生成的 ST2K- 离线授权码会显示在这里，直接复制发给朋友即可...")
        self.ed_out.setStyleSheet("font-family: Consolas, monospace; font-size: 12px; color: #38bdf8;")
        cl.addWidget(self.ed_out)
        lay.addWidget(card)

        # 已签发台账表
        hdr_row = QtWidgets.QHBoxLayout()
        hdr_row.addWidget(QtWidgets.QLabel("已签发名额台账（同一机器码重复签发不重复占名额）："))
        hdr_row.addStretch()
        btn_copy_sel = QtWidgets.QPushButton("复制选中行授权码")
        btn_copy_sel.clicked.connect(self._copy_selected)
        btn_del = QtWidgets.QPushButton("删除选中记录（释放名额）")
        btn_del.setProperty("class", "Danger")
        btn_del.clicked.connect(self._delete_selected)
        hdr_row.addWidget(btn_copy_sel)
        hdr_row.addWidget(btn_del)
        lay.addLayout(hdr_row)

        self.tbl = QtWidgets.QTableWidget(0, 6)
        self.tbl.setHorizontalHeaderLabels(["#", "备注", "绑定机器码", "有效期", "签发时间", "离线授权码"])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.tbl.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        hh = self.tbl.horizontalHeader()
        for c in (0, 1, 2, 3, 4):
            hh.setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(5, QtWidgets.QHeaderView.Stretch)
        lay.addWidget(self.tbl, 1)

    def _on_quota_changed(self, v):
        self.max_seats = int(v)
        self._save_records()
        self._update_quota_label()

    def _update_quota_label(self):
        used = len(self.records)
        col = "#ef4444" if used >= self.max_seats else "#38bdf8"
        self.lbl_quota.setStyleSheet(f"font-size: 14px; font-weight: 700; color: {col}; padding-left: 8px;")
        self.lbl_quota.setText(f"已签发：{used} / {self.max_seats} 台")

    def _refresh_table(self):
        self.tbl.setRowCount(len(self.records))
        for i, rec in enumerate(self.records):
            exp_txt = "永久" if rec.get("expire", "0") == "0" else rec["expire"]
            vals = [str(i + 1), rec.get("note", ""), rec["machine_id"], exp_txt, rec.get("issued_at", ""), rec["token"]]
            for c, val in enumerate(vals):
                it = QtWidgets.QTableWidgetItem(val)
                if c in (0, 2, 3):
                    it.setTextAlignment(QtCore.Qt.AlignCenter)
                self.tbl.setItem(i, c, it)
        self._update_quota_label()

    def _generate_license(self):
        mid = licmgr.normalize_machine_id(self.ed_mid.text())
        if not mid:
            QtWidgets.QMessageBox.warning(self, "机器码无效", "请输入有效的 16 位十六进制机器码（例如 758B-31DB-A25D-79EF）。")
            return
        existing_idx = next((i for i, r in enumerate(self.records) if r["machine_id"] == mid), -1)
        if existing_idx < 0 and len(self.records) >= self.max_seats:
            QtWidgets.QMessageBox.warning(
                self, "已达到名额上限",
                f"当前已签发 {len(self.records)} / {self.max_seats} 台电脑，已达到名额上限！\n"
                f"如需继续发放，请先删除旧记录释放名额，或调高右上角名额上限。",
            )
            return

        note = self.ed_note.text().strip() or f"用户{len(self.records) + 1}"
        days = int(self.cmb_exp.currentData() or 0)
        exp_str = "0" if days <= 0 else (date.today() + timedelta(days=days)).strftime("%Y-%m-%d")

        token = licmgr.sign_license(self.seed, mid, note=note, expire_date=exp_str)
        # 自验签确保绝对有效
        ok, res = licmgr.verify_license_token(token, expected_machine_id=mid, pub_hex=self.pub_hex)
        if not ok:
            QtWidgets.QMessageBox.critical(self, "自验失败", f"签发异常：{res}")
            return

        rec = {
            "machine_id": mid,
            "note": note,
            "expire": exp_str,
            "issued_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "token": token,
        }
        if existing_idx >= 0:
            self.records[existing_idx] = rec
            self.lbl_msg.setText(f"✓ 已为同一台机器 {mid} 重新签发并覆盖台账（不额外占名额）")
        else:
            self.records.append(rec)
            self.lbl_msg.setText(f"✓ 签发成功！已自动复制并记入台账（当前 {len(self.records)}/{self.max_seats}）")

        self._save_records()
        self._refresh_table()
        self.ed_out.setPlainText(token)
        QtWidgets.QApplication.clipboard().setText(token)

    def _copy_out(self):
        t = self.ed_out.toPlainText().strip()
        if t:
            QtWidgets.QApplication.clipboard().setText(t)
            self.lbl_msg.setText("✓ 已复制授权码到剪贴板")

    def _copy_selected(self):
        r = self.tbl.currentRow()
        if 0 <= r < len(self.records):
            QtWidgets.QApplication.clipboard().setText(self.records[r]["token"])
            self.lbl_msg.setText(f"✓ 已复制「{self.records[r]['note']}」的授权码")

    def _delete_selected(self):
        r = self.tbl.currentRow()
        if 0 <= r < len(self.records):
            rec = self.records[r]
            ans = QtWidgets.QMessageBox.question(
                self, "确认删除",
                f"确定从台账删除「{rec['note']} ({rec['machine_id']})」以释放 1 个名额吗？\n"
                f"（注：离线模式下，已发出的旧码在原电脑仍有效，删除仅释放本地台账名额。）",
            )
            if ans == QtWidgets.QMessageBox.Yes:
                self.records.pop(r)
                self._save_records()
                self._refresh_table()


def main():
    app = QtWidgets.QApplication(sys.argv)
    app.setStyleSheet(KEYGEN_QSS)
    w = KeygenWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
