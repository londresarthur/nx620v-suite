"""
Cliente puro-Python (zero dependências externas) para a API criptografada
TP-Link GDPR (/cgi_gdpr?9) do roteador NX620v.

Implementa AES-128-CBC (FIPS-197 + PKCS#7), RSA-512 sem padding (modo flag=0
usado em js/encrypt.js da TP-Link) e MD5 usando apenas a biblioteca padrão.
"""

from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
import http.client
import json
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional


# --- AES-128 puro-Python (FIPS-197) ---

_SBOX = [
    0x63,0x7C,0x77,0x7B,0xF2,0x6B,0x6F,0xC5,0x30,0x01,0x67,0x2B,0xFE,0xD7,0xAB,0x76,
    0xCA,0x82,0xC9,0x7D,0xFA,0x59,0x47,0xF0,0xAD,0xD4,0xA2,0xAF,0x9C,0xA4,0x72,0xC0,
    0xB7,0xFD,0x93,0x26,0x36,0x3F,0xF7,0xCC,0x34,0xA5,0xE5,0xF1,0x71,0xD8,0x31,0x15,
    0x04,0xC7,0x23,0xC3,0x18,0x96,0x05,0x9A,0x07,0x12,0x80,0xE2,0xEB,0x27,0xB2,0x75,
    0x09,0x83,0x2C,0x1A,0x1B,0x6E,0x5A,0xA0,0x52,0x3B,0xD6,0xB3,0x29,0xE3,0x2F,0x84,
    0x53,0xD1,0x00,0xED,0x20,0xFC,0xB1,0x5B,0x6A,0xCB,0xBE,0x39,0x4A,0x4C,0x58,0xCF,
    0xD0,0xEF,0xAA,0xFB,0x43,0x4D,0x33,0x85,0x45,0xF9,0x02,0x7F,0x50,0x3C,0x9F,0xA8,
    0x51,0xA3,0x40,0x8F,0x92,0x9D,0x38,0xF5,0xBC,0xB6,0xDA,0x21,0x10,0xFF,0xF3,0xD2,
    0xCD,0x0C,0x13,0xEC,0x5F,0x97,0x44,0x17,0xC4,0xA7,0x7E,0x3D,0x64,0x5D,0x19,0x73,
    0x60,0x81,0x4F,0xDC,0x22,0x2A,0x90,0x88,0x46,0xEE,0xB8,0x14,0xDE,0x5E,0x0B,0xDB,
    0xE0,0x32,0x3A,0x0A,0x49,0x06,0x24,0x5C,0xC2,0xD3,0xAC,0x62,0x91,0x95,0xE4,0x79,
    0xE7,0xC8,0x37,0x6D,0x8D,0xD5,0x4E,0xA9,0x6C,0x56,0xF4,0xEA,0x65,0x7A,0xAE,0x08,
    0xBA,0x78,0x25,0x2E,0x1C,0xA6,0xB4,0xC6,0xE8,0xDD,0x74,0x1F,0x4B,0xBD,0x8B,0x8A,
    0x70,0x3E,0xB5,0x66,0x48,0x03,0xF6,0x0E,0x61,0x35,0x57,0xB9,0x86,0xC1,0x1D,0x9E,
    0xE1,0xF8,0x98,0x11,0x69,0xD9,0x8E,0x94,0x9B,0x1E,0x87,0xE9,0xCE,0x55,0x28,0xDF,
    0x8C,0xA1,0x89,0x0D,0xBF,0xE6,0x42,0x68,0x41,0x99,0x2D,0x0F,0xB0,0x54,0xBB,0x16,
]

_INV_SBOX = [0] * 256
for _i, _v in enumerate(_SBOX):
    _INV_SBOX[_v] = _i

_RCON = [0x00, 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36]


def _xtime(a: int) -> int:
    return ((a << 1) ^ 0x1B) & 0xFF if (a & 0x80) else (a << 1)


def _gmul(a: int, b: int) -> int:
    p = 0
    for _ in range(8):
        if b & 1:
            p ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1B
        b >>= 1
    return p


class _AES128:
    def __init__(self, key: bytes):
        if len(key) != 16:
            raise ValueError("Chave AES-128 deve ter 16 bytes.")
        self.rk = self._expand_key(key)

    @staticmethod
    def _expand_key(key: bytes) -> List[List[int]]:
        w = [list(key[i : i + 4]) for i in range(0, 16, 4)]
        for i in range(4, 44):
            temp = w[i - 1][:]
            if i % 4 == 0:
                temp = [_SBOX[b] for b in (temp[1:] + temp[:1])]
                temp[0] ^= _RCON[i // 4]
            w.append([w[i - 4][j] ^ temp[j] for j in range(4)])
        return [w[i] + w[i + 1] + w[i + 2] + w[i + 3] for i in range(0, 44, 4)]

    @staticmethod
    def _add_round_key(s: List[int], rk: List[int]) -> None:
        for i in range(16):
            s[i] ^= rk[i]

    def encrypt_block(self, block: bytes) -> bytes:
        s = list(block)
        self._add_round_key(s, self.rk[0])
        for rnd in range(1, 10):
            s = [_SBOX[b] for b in s]
            # ShiftRows (column-major)
            s = [
                s[0], s[5], s[10], s[15],
                s[4], s[9], s[14], s[3],
                s[8], s[13], s[2], s[7],
                s[12], s[1], s[6], s[11],
            ]
            # MixColumns
            for c in range(0, 16, 4):
                a0, a1, a2, a3 = s[c], s[c + 1], s[c + 2], s[c + 3]
                t = a0 ^ a1 ^ a2 ^ a3
                s[c] ^= t ^ _xtime(a0 ^ a1)
                s[c + 1] ^= t ^ _xtime(a1 ^ a2)
                s[c + 2] ^= t ^ _xtime(a2 ^ a3)
                s[c + 3] ^= t ^ _xtime(a3 ^ a0)
            self._add_round_key(s, self.rk[rnd])
        s = [_SBOX[b] for b in s]
        s = [
            s[0], s[5], s[10], s[15],
            s[4], s[9], s[14], s[3],
            s[8], s[13], s[2], s[7],
            s[12], s[1], s[6], s[11],
        ]
        self._add_round_key(s, self.rk[10])
        return bytes(s)

    def decrypt_block(self, block: bytes) -> bytes:
        s = list(block)
        self._add_round_key(s, self.rk[10])
        for rnd in range(9, 0, -1):
            # InvShiftRows
            s = [
                s[0], s[13], s[10], s[7],
                s[4], s[1], s[14], s[11],
                s[8], s[5], s[2], s[15],
                s[12], s[9], s[6], s[3],
            ]
            s = [_INV_SBOX[b] for b in s]
            self._add_round_key(s, self.rk[rnd])
            # InvMixColumns
            for c in range(0, 16, 4):
                a0, a1, a2, a3 = s[c], s[c + 1], s[c + 2], s[c + 3]
                s[c] = _gmul(a0, 14) ^ _gmul(a1, 11) ^ _gmul(a2, 13) ^ _gmul(a3, 9)
                s[c + 1] = _gmul(a0, 9) ^ _gmul(a1, 14) ^ _gmul(a2, 11) ^ _gmul(a3, 13)
                s[c + 2] = _gmul(a0, 13) ^ _gmul(a1, 9) ^ _gmul(a2, 14) ^ _gmul(a3, 11)
                s[c + 3] = _gmul(a0, 11) ^ _gmul(a1, 13) ^ _gmul(a2, 9) ^ _gmul(a3, 14)
        s = [
            s[0], s[13], s[10], s[7],
            s[4], s[1], s[14], s[11],
            s[8], s[5], s[2], s[15],
            s[12], s[9], s[6], s[3],
        ]
        s = [_INV_SBOX[b] for b in s]
        self._add_round_key(s, self.rk[0])
        return bytes(s)

    def encrypt_cbc_b64(self, plaintext: str, iv: bytes) -> str:
        raw = plaintext.encode("utf-8")
        pad_len = 16 - (len(raw) % 16)
        raw += bytes([pad_len] * pad_len)
        out = bytearray()
        prev = iv
        for i in range(0, len(raw), 16):
            xored = bytes(a ^ b for a, b in zip(raw[i : i + 16], prev))
            ct = self.encrypt_block(xored)
            out.extend(ct)
            prev = ct
        return base64.b64encode(bytes(out)).decode("ascii")

    def decrypt_cbc_b64(self, b64_text: str, iv: bytes) -> str:
        ct = base64.b64decode(b64_text.strip())
        if len(ct) == 0 or len(ct) % 16 != 0:
            raise ValueError("Ciphertext AES inválido.")
        out = bytearray()
        prev = iv
        for i in range(0, len(ct), 16):
            blk = ct[i : i + 16]
            pt = bytes(a ^ b for a, b in zip(self.decrypt_block(blk), prev))
            out.extend(pt)
            prev = blk
        pad_len = out[-1]
        if not (1 <= pad_len <= 16) or any(b != pad_len for b in out[-pad_len:]):
            raise ValueError("Padding PKCS#7 inválido na resposta AES.")
        out = out[:-pad_len]
        return out.decode("utf-8", errors="replace")


def _tplink_rsa_nopad_512(text: str, nn_hex: str, ee_hex: str) -> str:
    """
    Replica $.rsa.encrypt(val, nn, ee, 512, 0) de js/encrypt.js da TP-Link:
    divide em blocos de 64 bytes (zero-padded à direita) e faz m^e mod n em hex.
    """
    n = int(nn_hex, 16)
    e = int(ee_hex, 16)
    raw = text.encode("utf-8")
    out_hex = []
    block_size = 64  # 512 bits
    for i in range(0, len(raw), block_size):
        chunk = raw[i : i + block_size]
        if len(chunk) < block_size:
            chunk = chunk + b"\x00" * (block_size - len(chunk))
        m = int.from_bytes(chunk, "big")
        c = pow(m, e, n)
        out_hex.append(f"{c:0128x}")
    return "".join(out_hex)


_ZERO_STACK_OIDS = {
    "DEV2_DEV_INFO",
    "DEV2_SSH_CFG",
    "DEV2_MANAGEMENT_SERVER",
    "FW_CHECK",
    "FW_AUTO_UPGRADE",
    "FW_FORCE_UPGRADE",
    "DEV2_BULKDATA",
}


class TPLinkAPIError(RuntimeError):
    pass


class TPLinkGDPRClient:
    """Cliente autenticado para o NX620v via /cgi_gdpr?9 (thread-safe)."""

    def __init__(self, host: str = "192.168.1.1", timeout: float = 10.0):
        self.host = host
        self.base = f"http://{host}"
        self.timeout = timeout
        self._lock = threading.RLock()
        self._password: str = ""
        self._username: str = "admin"
        self.cookie: str = ""
        self.token: str = ""
        self.nn: str = ""
        self.ee: str = ""
        self.seq: int = 0
        self.aes_key: str = ""
        self.aes_iv: str = ""
        self.pwd_hash: str = ""
        self._aes: Optional[_AES128] = None
        self._referer: str = f"{self.base}/"
        self._session_depth: int = 0

    def configure(self, password: str, username: str = "admin") -> None:
        """Armazena credenciais para login sob demanda sem abrir sessão HTTP antecipada."""
        with self._lock:
            self._password = password
            self._username = username
            self.cookie = ""
            self.token = ""

    def _http(
        self,
        path: str,
        method: str = "GET",
        body: Optional[str] = None,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> tuple[int, dict, List[str], str]:
        url = f"{self.base}{path}"
        headers = {"Referer": self._referer, "Connection": "close"}
        if self.cookie:
            headers["Cookie"] = self.cookie
        if self.token:
            headers["TokenID"] = self.token
        if body is not None:
            headers["Content-Type"] = "text/plain"
        if extra_headers:
            headers.update(extra_headers)
        data = body.encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                resp_headers = dict(resp.headers.items())
                set_cookies = resp.headers.get_all("Set-Cookie") or []
                text = resp.read().decode("utf-8", errors="replace")
                return resp.status, resp_headers, set_cookies, text
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", errors="replace")
            set_cookies = exc.headers.get_all("Set-Cookie") if exc.headers else []
            return exc.code, dict(exc.headers.items()) if exc.headers else {}, set_cookies or [], text

    def _gen_aes_key_iv(self) -> None:
        k = "".join(str(secrets.randbelow(10)) for _ in range(16))
        v = "".join(str(secrets.randbelow(10)) for _ in range(16))
        self.aes_key = k
        self.aes_iv = v
        self._aes = _AES128(k.encode("ascii"))

    def _encrypt_payload(self, plaintext: str, is_login: bool = False) -> str:
        assert self._aes is not None
        enc_data = self._aes.encrypt_cbc_b64(plaintext, self.aes_iv.encode("ascii"))
        seq_sum = self.seq + len(enc_data)
        if is_login:
            sig_plain = f"key={self.aes_key}&iv={self.aes_iv}&h={self.pwd_hash}&s={seq_sum}"
        else:
            sig_plain = f"h={self.pwd_hash}&s={seq_sum}"
        sign = _tplink_rsa_nopad_512(sig_plain, self.nn, self.ee)
        return f"sign={sign}\r\ndata={enc_data}\r\n"

    def _decrypt_response(self, raw: str) -> str:
        assert self._aes is not None
        raw = raw.strip()
        if not raw:
            return ""
        try:
            return self._aes.decrypt_cbc_b64(raw, self.aes_iv.encode("ascii"))
        except Exception as exc:
            if raw.startswith("{") or raw.startswith("["):
                return raw
            raise TPLinkAPIError(f"Falha ao descriptografar resposta TP-Link: {exc}") from exc

    def login(self, password: str, username: str = "admin") -> None:
        """
        Autentica no roteador.
        Use username='admin' para /superadmin ou username='user' para /.
        """
        with self._lock:
            self._password = password
            self._username = username
            page = "/superadmin" if username == "admin" else "/"
            self._referer = f"{self.base}{page}"
            self.cookie = ""
            self.token = ""

            # Inicializa contexto (especialmente importante para /superadmin)
            _, _, _, page_html = self._http(page, method="GET")
            if "user account has logged in" in page_html.lower():
                raise TPLinkAPIError(
                    "Conflito de sessão web: há um navegador logado em 192.168.1.1 (conta user). "
                    "Faça logout na página do roteador antes de executar esta ação TR-181."
                )

            status, _, _, parm_txt = self._http("/cgi/getGDPRParm", method="POST", body="")
            if status != 200:
                raise TPLinkAPIError(f"getGDPRParm falhou (HTTP {status})")

            m_nn = re.search(r'var\s+nn\s*=\s*"([^"]+)"', parm_txt)
            m_ee = re.search(r'var\s+ee\s*=\s*"([^"]+)"', parm_txt)
            m_seq = re.search(r'var\s+seq\s*=\s*"([^"]+)"', parm_txt)
            if not (m_nn and m_ee and m_seq):
                raise TPLinkAPIError(f"Parâmetros GDPR ausentes: {parm_txt[:200]}")

            self.nn = m_nn.group(1)
            self.ee = m_ee.group(1)
            self.seq = int(m_seq.group(1))
            self.pwd_hash = hashlib.md5(f"{username}{password}".encode("utf-8")).hexdigest()
            self._gen_aes_key_iv()

            login_obj = {
                "data": {
                    "UserName": base64.b64encode(username.encode("utf-8")).decode("ascii"),
                    "Passwd": base64.b64encode(password.encode("utf-8")).decode("ascii"),
                    "Action": "1",
                    "stack": "0,0,0,0,0,0",
                    "pstack": "0,0,0,0,0,0",
                },
                "operation": "cgi",
                "oid": "/cgi/login",
            }
            body = self._encrypt_payload(json.dumps(login_obj, separators=(",", ":")), is_login=True)
            status, headers, set_cookies, resp_raw = self._http("/cgi_gdpr?9", method="POST", body=body)
            jsession = ""
            for sc in set_cookies:
                if "JSESSIONID=" in sc and "deleted" not in sc:
                    jsession = sc.split(";", 1)[0].strip()
                    break
            if not jsession:
                fallback = headers.get("Set-Cookie") or headers.get("set-cookie") or ""
                if "JSESSIONID=" in fallback and "deleted" not in fallback:
                    jsession = fallback.split(";", 1)[0].strip()
            if status != 200 or not jsession:
                try:
                    dec = self._decrypt_response(resp_raw)
                except Exception:
                    dec = resp_raw[:200]
                raise TPLinkAPIError(f"Falha no login ({username}): HTTP {status}, resp={dec!r}")

            self.cookie = jsession

            _, _, _, home_html = self._http(page, method="GET")
            if "user account has logged in" in home_html.lower():
                self.cookie = ""
                self.token = ""
                raise TPLinkAPIError(
                    "Conflito de sessão web: há um navegador logado em 192.168.1.1 (conta user). "
                    "Faça logout na página do roteador antes de executar esta ação TR-181."
                )
            m_tok = re.search(r'var\s+token\s*=\s*"([^"]+)"', home_html)
            if not m_tok:
                raise TPLinkAPIError("Não foi possível extrair TokenID após login.")
            self.token = m_tok.group(1)
            self._referer = f"{self.base}/"

    def logout(self) -> None:
        """Encerra a sessão ativa via /cgi/logout para liberar imediatamente a GUI web 192.168.1.1."""
        with self._lock:
            if not self.cookie or not self.token or self._aes is None:
                self.cookie = ""
                self.token = ""
                return
            try:
                req_obj = {
                    "data": {"stack": "0,0,0,0,0,0", "pstack": "0,0,0,0,0,0"},
                    "operation": "cgi",
                    "oid": "/cgi/logout",
                }
                body = self._encrypt_payload(json.dumps(req_obj, separators=(",", ":")) + "\r\n", is_login=False)
                self._http("/cgi_gdpr?9", method="POST", body=body)
            except Exception:
                pass
            finally:
                self.cookie = ""
                self.token = ""

    @contextmanager
    def session(self):
        """Agrupa chamadas TR-181 em uma única sessão efêmera e faz /cgi/logout ao sair."""
        with self._lock:
            self._session_depth += 1
            try:
                yield self
            finally:
                self._session_depth = max(0, self._session_depth - 1)
                if self._session_depth == 0:
                    self.logout()

    def dm(self, oid: str, operation: str = "go", data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        with self._lock:
            if self._session_depth == 0:
                with self.session():
                    return self.dm(oid, operation, data)
            if (not self.cookie or not self.token) and self._password:
                self.login(self._password, self._username)
            is_read = operation.lower() in ("go", "gl")
            default_stack = "0,0,0,0,0,0" if (operation.lower() == "gl" or oid in _ZERO_STACK_OIDS) else "1,0,0,0,0,0"
            payload_data: Dict[str, Any] = {"stack": default_stack, "pstack": "0,0,0,0,0,0"}
            if data:
                for k, v in data.items():
                    if isinstance(v, bool):
                        payload_data[k] = "1" if v else "0"
                    elif isinstance(v, (int, float)):
                        payload_data[k] = str(v)
                    else:
                        payload_data[k] = v
            req_obj = {"data": payload_data, "operation": operation, "oid": oid}
            max_attempts = 2 if is_read else 1
            for attempt in range(max_attempts):
                body = self._encrypt_payload(json.dumps(req_obj, separators=(",", ":")) + "\r\n", is_login=False)
                try:
                    status, _, _, raw = self._http("/cgi_gdpr?9", method="POST", body=body)
                except (http.client.RemoteDisconnected, urllib.error.URLError, OSError) as exc:
                    if attempt + 1 < max_attempts and self._password:
                        self.login(self._password, self._username)
                        continue
                    raise TPLinkAPIError(f"Erro HTTP em DM {oid} ({operation}): {exc}") from exc

                if status in (401, 403, 406) and self._password and attempt == 0:
                    self.login(self._password, self._username)
                    if not is_read:
                        # Para escrita rejeitada por sessão expirada ANTES de executar, tenta uma vez após relogin
                        body = self._encrypt_payload(json.dumps(req_obj, separators=(",", ":")) + "\r\n", is_login=False)
                        status, _, _, raw = self._http("/cgi_gdpr?9", method="POST", body=body)
                    else:
                        continue
                if status != 200:
                    raise TPLinkAPIError(f"DM {oid} ({operation}) falhou: HTTP {status}")
                dec = self._decrypt_response(raw)
                try:
                    return json.loads(dec)
                except json.JSONDecodeError as exc:
                    if attempt + 1 < max_attempts and self._password:
                        self.login(self._password, self._username)
                        continue
                    raise TPLinkAPIError(f"Resposta inválida de {oid}: {dec[:300]}") from exc
            raise TPLinkAPIError(f"Falha inesperada em DM {oid}")

    # --- Helpers de alto nível ---

    def ensure_ssh_enabled(self, lifetime: int = 7200, force_restart: bool = False) -> Dict[str, Any]:
        """Habilita (ou reinicia) o SSH local (porta 22) via DEV2_SSH_CFG (requer login admin)."""
        with self.session():
            safe_life = max(0, min(7200, int(lifetime)))
            if not force_restart:
                try:
                    cur = self.dm("DEV2_SSH_CFG", "go", {"stack": "0,0,0,0,0,0"}).get("data", {})
                    if str(cur.get("localEnabled")) == "1":
                        return {"success": True, "already_enabled": True, "data": cur}
                except Exception:
                    pass
            else:
                self.dm("DEV2_SSH_CFG", "so", {"stack": "0,0,0,0,0,0", "localEnabled": "0"})
                time.sleep(0.4)
            return self.dm(
                "DEV2_SSH_CFG",
                "so",
                {
                    "stack": "0,0,0,0,0,0",
                    "localEnabled": "1",
                    "sessionLifeTime": str(safe_life),
                },
            )

    def get_device_info(self) -> Dict[str, Any]:
        return self.dm("DEV2_DEV_INFO", "go", {"stack": "0,0,0,0,0,0"}).get("data", {})

    def get_wan_cfg(self) -> Dict[str, Any]:
        return self.dm("DEV2_LTE_WAN_CFG", "go", {"stack": "1,0,0,0,0,0"}).get("data", {})

    def set_network_mode(self, mode: str) -> Dict[str, Any]:
        """
        Define modo na interface web:
        '5G Preferred', '5G Only', '4G Preferred', '4G Only', '3G Only'.
        """
        return self.dm("DEV2_LTE_WAN_CFG", "so", {"stack": "1,0,0,0,0,0", "networkPreferredModeSelected": mode})

    def get_link_cfg(self) -> Dict[str, Any]:
        return self.dm("DEV2_LTE_LINK_CFG", "go", {"stack": "1,0,0,0,0,0"}).get("data", {})

    def get_serving_cells(self) -> List[Dict[str, Any]]:
        cells = self.dm("DEV2_LTE_SERVING_CELL_INFO", "gl", {"stack": "0,0,0,0,0,0"}).get("data", [])
        out: List[Dict[str, Any]] = []
        for c in cells:
            if c.get("cellConnectionStatus") == "1":
                out.append(c)
                continue
            pci_raw = str(c.get("PCI", "")).strip()
            if pci_raw.isdigit() and int(pci_raw) >= 0:
                out.append(c)
        return out

    def get_web_locks(self) -> Dict[str, Any]:
        with self.session():
            return {
                "4g": self.dm("DEV2_LTE_4G_CELL_LOCK", "go", {"stack": "1,0,0,0,0,0"}).get("data", {}),
                "5g": self.dm("DEV2_LTE_5G_CELL_LOCK", "go", {"stack": "1,0,0,0,0,0"}).get("data", {}),
                "band_search": self.dm("DEV2_LTE_BAND_SEARCH", "go", {"stack": "1,0,0,0,0,0"}).get("data", {}),
            }

    def set_web_4g_cell_lock(self, enable: bool, earfcn: Optional[int] = None, pci: Optional[int] = None) -> Dict[str, Any]:
        data: Dict[str, Any] = {"stack": "1,0,0,0,0,0", "lteCelllockEnable": "1" if enable else "0"}
        if enable:
            if earfcn is None or pci is None:
                raise ValueError("Web UI 4G Cell Lock exige EARFCN e PCI (0..503).")
            data["EARFCN"] = str(earfcn)
            data["pci"] = str(pci)
        return self.dm("DEV2_LTE_4G_CELL_LOCK", "so", data)

    def set_web_5g_cell_lock(
        self,
        enable: bool,
        nrarfcn: Optional[int] = None,
        pci: Optional[int] = None,
        band: Optional[int] = None,
        scs: int = 30,
    ) -> Dict[str, Any]:
        data: Dict[str, Any] = {"stack": "1,0,0,0,0,0", "nrCelllockEnable": "1" if enable else "0"}
        if enable:
            if nrarfcn is None or pci is None or band is None:
                raise ValueError("5G Cell Lock exige NRARFCN, PCI e Band (ex.: 78).")
            data["NRARFCN"] = str(nrarfcn)
            data["pci"] = str(pci)
            data["band"] = str(band)
            data["scs"] = str(scs)
        return self.dm("DEV2_LTE_5G_CELL_LOCK", "so", data)

    def set_web_band_selection(self, manual: bool, bands: Optional[List[str]] = None) -> Dict[str, Any]:
        data: Dict[str, Any] = {"stack": "1,0,0,0,0,0", "selectedMode": "2" if manual else "1"}
        if manual and bands:
            data["selectedBand"] = ";".join(bands)
        return self.dm("DEV2_LTE_BAND_SEARCH", "so", data)
