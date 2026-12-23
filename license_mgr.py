# -*- coding: utf-8 -*-
"""
离线一机一码授权模块 (Ed25519 非对称数字签名)
- ShotTimer.exe 中仅内置【公钥】，绝不包含私钥
- 硬件机器码读取纯走 Windows 注册表 + Kernel32 API（无黑框、毫秒级、兼容 Win10/Win11）
- 私钥仅保存在作者本地的 owner_tools/owner_private_key.json 中，用于发码器离线签发授权码
"""
import os
import json
import base64
import ctypes
import hashlib
from datetime import date, datetime

try:
    import winreg
except ImportError:
    winreg = None

from core import app_dir

# ==============================================================================
# 纯 Python RFC 8032 Ed25519 实现（零第三方加密依赖，验签仅需 ~2ms）
# ==============================================================================
_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _ed_recover_x(y, sign):
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = x * _I % _P
    if (x * x - x2) % _P != 0:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x


def _ed_point_add(p1, p2):
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = (y1 - x1) * (y2 - x2) % _P
    b = (y1 + x1) * (y2 + x2) % _P
    c = 2 * t1 * t2 * _D % _P
    d = 2 * z1 * z2 % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _ed_point_mul(s, pt):
    res = (0, 1, 1, 0)
    cur = pt
    while s > 0:
        if s & 1:
            res = _ed_point_add(res, cur)
        cur = _ed_point_add(cur, cur)
        s >>= 1
    return res


def _ed_point_encode(pt):
    x, y, z, _ = pt
    zi = pow(z, _P - 2, _P)
    x = x * zi % _P
    y = y * zi % _P
    bits = y | ((x & 1) << 255)
    return bits.to_bytes(32, "little")


def _ed_point_decode(b):
    if len(b) != 32:
        return None
    bits = int.from_bytes(b, "little")
    y = bits & ((1 << 255) - 1)
    sign = bits >> 255
    x = _ed_recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, x * y % _P)


_BY = 4 * pow(5, _P - 2, _P) % _P
_BX = _ed_recover_x(_BY, 0)
_B = (_BX, _BY, 1, _BX * _BY % _P)


def _sha512_int(data):
    return int.from_bytes(hashlib.sha512(data).digest(), "little")


def ed25519_public_key(seed32):
    h = hashlib.sha512(seed32).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return _ed_point_encode(_ed_point_mul(a, _B))


def ed25519_sign(seed32, msg):
    h = hashlib.sha512(seed32).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    prefix = h[32:]
    pub = _ed_point_encode(_ed_point_mul(a, _B))
    r = _sha512_int(prefix + msg) % _L
    R = _ed_point_encode(_ed_point_mul(r, _B))
    k = _sha512_int(R + pub + msg) % _L
    S = (r + k * a) % _L
    return R + S.to_bytes(32, "little")


def ed25519_verify(pub32, msg, sig64):
    if len(pub32) != 32 or len(sig64) != 64:
        return False
    A = _ed_point_decode(pub32)
    R = _ed_point_decode(sig64[:32])
    if A is None or R is None:
        return False
    S = int.from_bytes(sig64[32:], "little")
    if S >= _L:
        return False
    k = _sha512_int(sig64[:32] + pub32 + msg) % _L
    lhs = _ed_point_mul(S, _B)
    rhs = _ed_point_add(R, _ed_point_mul(k, A))
    return _ed_point_encode(lhs) == _ed_point_encode(rhs)


# ==============================================================================
# 本软件内置公钥（仅用于验签，无法反推私钥或伪造授权码）
# ==============================================================================
PUBLIC_KEY_HEX = "0e6de5f4a0b2ec43140d641e9e00f075da9c86bee9b413f0c48b622697899b7f"
LICENSE_PREFIX = "ST2K-"


def license_file_path():
    return os.path.join(app_dir(), "license.key")


def _b64u_encode(b):
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def _b64u_decode(s):
    s = s.strip()
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _read_reg(root, subkey, name):
    if winreg is None:
        return ""
    try:
        access = winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)
        with winreg.OpenKey(root, subkey, 0, access) as k:
            val, _ = winreg.QueryValueEx(k, name)
            return str(val).strip()
    except Exception:
        return ""


def _volume_serial_c():
    try:
        vol_serial = ctypes.c_uint32(0)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p("C:\\"),
            None, 0,
            ctypes.byref(vol_serial),
            None, None, None, 0,
        )
        return f"{vol_serial.value:08X}" if ok else ""
    except Exception:
        return ""


def get_machine_id():
    """读取稳定的 Windows 本机硬件特征并生成 16 位分组机器码：XXXX-XXXX-XXXX-XXXX"""
    parts = [
        _read_reg(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", "MachineGuid") if winreg else "",
        _read_reg(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS", "BaseBoardProduct") if winreg else "",
        _read_reg(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS", "SystemProductName") if winreg else "",
        _read_reg(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString") if winreg else "",
        _volume_serial_c(),
    ]
    raw = "ST2K27-HWID-V1|" + "|".join(parts)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16].upper()
    return f"{digest[0:4]}-{digest[4:8]}-{digest[8:12]}-{digest[12:16]}"


def normalize_machine_id(mid):
    s = "".join(ch for ch in (mid or "").upper() if ch in "0123456789ABCDEF")
    if len(s) != 16:
        return ""
    return f"{s[0:4]}-{s[4:8]}-{s[8:12]}-{s[12:16]}"


def sign_license(seed32, machine_id, note="", expire_date="0"):
    """仅由作者本地发码器调用：使用私钥为指定机器码签发离线授权码"""
    mid = normalize_machine_id(machine_id)
    if not mid:
        raise ValueError("机器码格式无效（应为 16 位十六进制，如 XXXX-XXXX-XXXX-XXXX）")
    payload = {
        "m": mid,
        "n": (note or "").strip()[:24],
        "e": (expire_date or "0").strip(),
    }
    p_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    sig = ed25519_sign(seed32, p_bytes)
    return f"{LICENSE_PREFIX}{_b64u_encode(p_bytes)}.{_b64u_encode(sig)}"


def verify_license_token(token, expected_machine_id=None, pub_hex=None):
    """
    离线验签授权码。
    返回 (ok: bool, info_or_err: dict | str)
    """
    tok = "".join((token or "").split())
    if not tok.startswith(LICENSE_PREFIX):
        return False, "授权码格式不正确（应以 ST2K- 开头）"
    body = tok[len(LICENSE_PREFIX):]
    if "." not in body:
        return False, "授权码不完整，请确认已完整复制"
    p_b64, s_b64 = body.split(".", 1)
    try:
        p_bytes = _b64u_decode(p_b64)
        sig = _b64u_decode(s_b64)
        pub = bytes.fromhex(pub_hex or PUBLIC_KEY_HEX)
    except Exception:
        return False, "授权码解码失败，请检查是否多复制了字符或空格"

    if not ed25519_verify(pub, p_bytes, sig):
        return False, "授权码签名无效或被篡改"

    try:
        payload = json.loads(p_bytes.decode("utf-8"))
    except Exception:
        return False, "授权码内容损坏"

    lic_mid = normalize_machine_id(payload.get("m", ""))
    cur_mid = normalize_machine_id(expected_machine_id or get_machine_id())
    if not lic_mid or lic_mid != cur_mid:
        return False, f"该授权码已绑定其他电脑（非本机机器码 {cur_mid}），无法在本机使用"

    exp = str(payload.get("e", "0")).strip()
    if exp and exp != "0":
        try:
            exp_d = datetime.strptime(exp, "%Y-%m-%d").date()
            if date.today() > exp_d:
                return False, f"授权码已于 {exp} 到期，请联系作者续期"
        except Exception:
            return False, "授权码有效期格式异常"

    return True, {
        "machine_id": lic_mid,
        "note": payload.get("n", "") or "授权用户",
        "expire": "永久有效" if (not exp or exp == "0") else f"至 {exp}",
        "expire_raw": exp,
    }


def load_and_verify_local_license(path=None):
    lp = path or license_file_path()
    if not os.path.exists(lp):
        return False, "尚未激活，请输入本机专属离线授权码"
    try:
        with open(lp, "r", encoding="utf-8") as f:
            tok = f.read().strip()
    except Exception as e:
        return False, f"读取授权文件失败：{e}"
    return verify_license_token(tok)


def save_license_token(token, path=None):
    lp = path or license_file_path()
    with open(lp, "w", encoding="utf-8") as f:
        f.write("".join((token or "").split()) + "\n")
    return lp
