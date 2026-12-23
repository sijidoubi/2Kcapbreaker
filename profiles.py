# -*- coding: utf-8 -*-
"""人物配置：每个人物（投篮包）一套绿窗数据，保存在 profiles.json"""
import os
import json
from datetime import datetime


class ProfileStore:
    def __init__(self, path):
        self.path = path
        self.active = None
        self.profiles = {}
        self.load()

    # ------------------------------------------------------------ 读写
    def load(self):
        self.profiles, self.active = {}, None
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.profiles = dict(data.get("profiles", {}))
                self.active = data.get("active")
            except (OSError, ValueError) as e:
                print(f"（人物配置文件读取失败，已忽略：{e}）")
        if self.active not in self.profiles:
            self.active = next(iter(self.profiles), None)

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"active": self.active, "profiles": self.profiles}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    # ------------------------------------------------------------ 查询
    def names(self):
        return list(self.profiles)

    def get(self, name=None):
        name = self.active if name is None else name
        return self.profiles.get(name) if name else None

    def index_of(self, name):
        names = self.names()
        return names.index(name) if name in names else -1

    # ------------------------------------------------------------ 修改
    def upsert(self, name, lo, hi, target=None, **meta):
        p = self.profiles.get(name, {})
        lo, hi = float(lo), float(hi)
        p.update({
            "green_lo": int(round(lo)),
            "green_hi": int(round(hi)),
            "target": int(round(target if target is not None else (lo + hi) / 2)),
            "updated": f"{datetime.now():%Y-%m-%d %H:%M}",
        })
        p.update({k: v for k, v in meta.items() if v is not None})
        self.profiles[name] = p
        self.active = name
        self.save()
        return p

    def set_target(self, target, name=None):
        p = self.get(name)
        if p is not None:
            p["target"] = int(round(target))
            self.save()

    def activate(self, name):
        if name in self.profiles:
            self.active = name
            self.save()
            return True
        return False

    def cycle(self, step):
        names = self.names()
        if not names:
            return None
        i = self.index_of(self.active)
        self.active = names[(i + step) % len(names)] if i >= 0 else names[0]
        self.save()
        return self.active

    def delete(self, name):
        if name in self.profiles:
            del self.profiles[name]
            if self.active == name:
                self.active = next(iter(self.profiles), None)
            self.save()
            return True
        return False

    def rename(self, old, new):
        if old not in self.profiles or not new or new in self.profiles:
            return False
        self.profiles = {(new if k == old else k): v for k, v in self.profiles.items()}
        if self.active == old:
            self.active = new
        self.save()
        return True
