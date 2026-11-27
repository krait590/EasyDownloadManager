"""隐私空间（Vault）模块。

三级加密：
- xor     : 快速，XOR 流 + 文件名混淆
- aes128  : 标准，AES-128-GCM（PBKDF2 派生密钥）
- aes256  : 高强度，AES-256-GCM + PBKDF2(100k 迭代)

文件以流式分块加密（每块独立 nonce），下载时可不经明文落盘直接写入。
目录名随机生成，位于 %APPDATA%/EDM/ 下，Windows 上设为隐藏属性。
"""
import os, io, json, time, hashlib, secrets, shutil, struct
from pathlib import Path
from typing import Optional, Callable, List, Dict, Any, Tuple, BinaryIO

from .config import data_dir, CATEGORY_DEFAULTS
from . import categorizer
from .models import VaultLevel

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives import hashes
    CRYPTO_OK = True
except ImportError:
    CRYPTO_OK = False

MAGIC = b"EDMVAULT1"
CHUNK_SIZE = 1024 * 1024
ENC_CHUNK = CHUNK_SIZE + 28   # 12(nonce) + 16(GCM tag)
ITER_STANDARD = 100_000
ITER_HIGH = 400_000

class VaultError(Exception):
    pass

def _hide_path(p: Path):
    try:
        import ctypes
        if os.name == "nt":
            ctypes.windll.kernel32.SetFileAttributesW(str(p), 0x02)  # FILE_ATTRIBUTE_HIDDEN
    except Exception:
        pass

def _secure_delete(path: Path, passes: int = 3):
    if not path.exists():
        return
    try:
        size = path.stat().st_size
        with open(path, "r+b") as f:
            for _ in range(passes):
                f.seek(0)
                left = size
                while left > 0:
                    chunk = secrets.token_bytes(min(1 << 20, left))
                    f.write(chunk)
                    left -= len(chunk)
                f.flush()
                os.fsync(f.fileno())
    except OSError:
        pass
    try:
        path.unlink()
    except OSError:
        pass

def _xor_encrypt(data: bytes, key: bytes) -> bytes:
    out = bytearray(len(data))
    klen = len(key)
    for i, b in enumerate(data):
        out[i] = b ^ key[i % klen]
    return bytes(out)

def _obfuscate_name(name: str, key: bytes) -> str:
    enc = _xor_encrypt(name.encode("utf-8"), key)
    return enc.hex()

def _deobfuscate_name(hexname: str, key: bytes) -> str:
    try:
        raw = bytes.fromhex(hexname)
        return _xor_encrypt(raw, key).decode("utf-8", errors="replace")
    except Exception:
        return hexname

class Vault:
    def __init__(self, db, root: Optional[Path] = None):
        self.db = db
        self.root = Path(root) if root else data_dir()
        self.root.mkdir(parents=True, exist_ok=True)
        self.meta_path = self.root / "vault_meta.json"
        self.files_dir: Optional[Path] = None
        self.level: str = VaultLevel.AES128.value
        self.salt: bytes = b""
        self.iterations: int = ITER_STANDARD
        self.created_at: float = 0.0
        self.pin: bool = False                     # 是否使用 6 位 PIN 码作为密码
        self.category_rules = list(CATEGORY_DEFAULTS)   # 隐私空间内自动分类规则
        self._key: Optional[bytes] = None          # AES 主密钥
        self._xor_key: Optional[bytes] = None      # XOR/文件名混淆密钥
        self._load_meta()

    # ---------- 元数据 ----------
    def _load_meta(self):
        if self.meta_path.exists():
            try:
                m = json.loads(self.meta_path.read_text(encoding="utf-8"))
                self.level = m.get("level", VaultLevel.AES128.value)
                self.salt = bytes.fromhex(m.get("salt", ""))
                self.iterations = int(m.get("iterations", ITER_STANDARD))
                self.created_at = float(m.get("created_at", 0))
                self.files_dir = self.root / m.get("dir_name", "vault_files")
                self.pin = bool(m.get("pin", False))
            except Exception:
                pass

    def _save_meta(self):
        m = {"version": "2.0", "level": self.level,
             "salt": self.salt.hex(), "iterations": self.iterations,
             "created_at": self.created_at,
             "pin": bool(self.pin),
             "dir_name": self.files_dir.name if self.files_dir else "vault_files"}
        self.meta_path.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")

    def exists(self) -> bool:
        return self.meta_path.exists() and self.files_dir is not None

    def is_mounted(self) -> bool:
        return self._key is not None or self._xor_key is not None

    # ---------- 创建 / 挂载 ----------
    def create(self, password: str, level: str = VaultLevel.AES128.value, pin: bool = False):
        if not password:
            raise VaultError("密码不能为空")
        if self.exists():
            raise VaultError("隐私空间已存在")
        self.pin = bool(pin)
        self.level = level
        self.salt = secrets.token_bytes(16)
        self.iterations = ITER_HIGH if level == VaultLevel.AES256.value else ITER_STANDARD
        self.created_at = time.time()
        name = "vault_" + secrets.token_hex(4)
        self.files_dir = self.root / name
        self.files_dir.mkdir(parents=True, exist_ok=True)
        _hide_path(self.files_dir)
        self._derive_keys(password)
        # 校验器
        verifier = self._encrypt_bytes(b"EDM_VAULT_CHECK" * 4)
        self._save_meta()
        m = json.loads(self.meta_path.read_text(encoding="utf-8"))
        m["verifier"] = verifier.hex()
        self.meta_path.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")

    def _derive_keys(self, password: str):
        if self.level == VaultLevel.XOR.value:
            self._xor_key = hashlib.sha256(password.encode("utf-8")).digest()
            self._key = None
            return
        if not CRYPTO_OK:
            raise VaultError("需要 cryptography 库支持 AES 加密: pip install cryptography")
        kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32,
                         salt=self.salt, iterations=self.iterations)
        raw = kdf.derive(password.encode("utf-8"))
        self._xor_key = raw[:16]
        self._key = raw if self.level == VaultLevel.AES256.value else raw[:16]

    def mount(self, password: str):
        if not self.exists():
            raise VaultError("隐私空间尚未创建")
        # 记录原会话密钥：若本次密码错误，恢复它们，避免打断正在进行的加密下载
        prev_key, prev_xor = self._key, self._xor_key
        self._derive_keys(password)
        m = json.loads(self.meta_path.read_text(encoding="utf-8"))
        verifier = bytes.fromhex(m.get("verifier", ""))
        try:
            check = self._decrypt_bytes(verifier)
        except Exception:
            self._key, self._xor_key = prev_key, prev_xor
            raise VaultError("密码错误")
        if check != b"EDM_VAULT_CHECK" * 4:
            self._key, self._xor_key = prev_key, prev_xor
            raise VaultError("密码错误")

    def lock(self):
        self._key = None
        self._xor_key = None

    # ---------- 手势密码（等价凭证：包裹/解开主密钥材料，不重新派生） ----------
    def _read_meta(self) -> dict:
        try:
            return json.loads(self.meta_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _write_meta(self, m: dict):
        self.meta_path.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")

    def has_pattern(self) -> bool:
        p = self._read_meta().get("pattern")
        return isinstance(p, dict) and bool(p.get("salt")) and bool(p.get("wrap"))

    def _pattern_wrap_key(self, seq: str, psalt: bytes) -> bytes:
        kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32,
                         salt=psalt, iterations=self.iterations)
        return kdf.derive(seq.encode("utf-8"))

    def _wrap_material(self, material: bytes, pkey: bytes) -> bytes:
        if self.level == VaultLevel.XOR.value:
            return _xor_encrypt(material, pkey)
        if not CRYPTO_OK:
            raise VaultError("缺少 cryptography")
        aes = AESGCM(pkey if self.level == VaultLevel.AES256.value else pkey[:16])
        nonce = secrets.token_bytes(12)
        return nonce + aes.encrypt(nonce, material, b"EDM_WRAP")

    def _unwrap_material(self, wrap: bytes, pkey: bytes) -> bytes:
        if self.level == VaultLevel.XOR.value:
            return _xor_encrypt(wrap, pkey)
        if not CRYPTO_OK:
            raise VaultError("缺少 cryptography")
        aes = AESGCM(pkey if self.level == VaultLevel.AES256.value else pkey[:16])
        return aes.decrypt(wrap[:12], wrap[12:], b"EDM_WRAP")

    def set_pattern(self, seq: str):
        if not self.is_mounted():
            raise VaultError("请先解锁隐私空间")
        seq = (seq or "").strip()
        if not seq or len(seq) < 4:
            raise VaultError("手势至少连接 4 个点")
        psalt = secrets.token_bytes(16)
        pkey = self._pattern_wrap_key(seq, psalt)
        material = (self._key or b"") + b"|" + (self._xor_key or b"")
        m = self._read_meta()
        m["pattern"] = {"salt": psalt.hex(), "wrap": self._wrap_material(material, pkey).hex()}
        self._write_meta(m)

    def clear_pattern(self):
        if not self.is_mounted():
            raise VaultError("请先解锁隐私空间")
        m = self._read_meta()
        m.pop("pattern", None)
        self._write_meta(m)

    def mount_pattern(self, seq: str):
        p = self._read_meta().get("pattern")
        if not (isinstance(p, dict) and p.get("salt") and p.get("wrap")):
            raise VaultError("未设置手势密码")
        # 记录原会话密钥：手势错误时恢复，避免打断正在进行的加密下载
        prev_key, prev_xor = self._key, self._xor_key
        try:
            pkey = self._pattern_wrap_key(seq or "", bytes.fromhex(p["salt"]))
            material = self._unwrap_material(bytes.fromhex(p["wrap"]), pkey)
            # 按 key|xor 拆回（各密钥长度由 level 唯一确定，分隔符位置固定）
            if self.level == VaultLevel.XOR.value:
                if len(material) != 1 + 32 or material[:1] != b"|":
                    raise VaultError("material 长度异常")
                self._key, self._xor_key = None, material[1:]
            else:
                klen = 32 if self.level == VaultLevel.AES256.value else 16
                if len(material) != klen + 1 + 16 or material[klen:klen + 1] != b"|":
                    raise VaultError("分隔符缺失")
                self._key, self._xor_key = material[:klen], material[klen + 1:]
        except Exception:
            self._key, self._xor_key = prev_key, prev_xor
            raise VaultError("手势错误")

    # ---------- 加解密原语 ----------
    def _encrypt_bytes(self, data: bytes) -> bytes:
        if self.level == VaultLevel.XOR.value:
            return _xor_encrypt(data, self._xor_key)
        if not CRYPTO_OK:
            raise VaultError("缺少 cryptography")
        aes = AESGCM(self._key)
        nonce = secrets.token_bytes(12)
        return nonce + aes.encrypt(nonce, data, b"EDM")

    def _decrypt_bytes(self, data: bytes) -> bytes:
        if self.level == VaultLevel.XOR.value:
            return _xor_encrypt(data, self._xor_key)
        if not CRYPTO_OK:
            raise VaultError("缺少 cryptography")
        aes = AESGCM(self._key)
        return aes.decrypt(data[:12], data[12:], b"EDM")

    def _chunk_overhead(self) -> int:
        return 0 if self.level == VaultLevel.XOR.value else 28

    def _write_chunk(self, f, chunk: bytes):
        blob = self._chunk_encrypt(chunk)
        f.write(struct.pack(">I", len(blob)))
        f.write(blob)

    def _read_chunk(self, f) -> Optional[bytes]:
        head = f.read(4)
        if not head:
            return None
        n = struct.unpack(">I", head)[0]
        blob = f.read(n)
        if len(blob) != n:
            raise VaultError("加密文件损坏：块长度不匹配")
        return self._chunk_decrypt(blob)

    def _chunk_encrypt(self, chunk: bytes) -> bytes:
        if self.level == VaultLevel.XOR.value:
            return _xor_encrypt(chunk, self._xor_key)
        if not CRYPTO_OK:
            raise VaultError("缺少 cryptography")
        aes = AESGCM(self._key)
        nonce = secrets.token_bytes(12)
        return nonce + aes.encrypt(nonce, chunk, b"EDM")

    def _chunk_decrypt(self, blob: bytes) -> bytes:
        if self.level == VaultLevel.XOR.value:
            return _xor_encrypt(blob, self._xor_key)
        if not CRYPTO_OK:
            raise VaultError("缺少 cryptography")
        aes = AESGCM(self._key)
        return aes.decrypt(blob[:12], blob[12:], b"EDM")

    def _stream_header(self) -> bytes:
        return MAGIC + bytes([{"xor": 1, "aes128": 2, "aes256": 3}[self.level]])

    # ---------- 文件操作 ----------
    def encrypt_file(self, src: Path, display_name: Optional[str] = None, note: str = "",
                     progress_cb: Optional[Callable[[int, int], None]] = None) -> Dict[str, Any]:
        """加密文件到隐私空间，返回索引条目 dict。"""
        if not self.is_mounted():
            raise VaultError("隐私空间未挂载")
        name = display_name or src.name
        enc_name = secrets.token_hex(8) + ".enc"
        enc_path = self.files_dir / enc_name
        total = src.stat().st_size
        done = 0
        with open(src, "rb") as fin, open(enc_path, "wb") as fout:
            fout.write(self._stream_header())
            while True:
                chunk = fin.read(CHUNK_SIZE)
                if not chunk: break
                self._write_chunk(fout, chunk)
                done += len(chunk)
                if progress_cb: progress_cb(done, total)
        entry = {
            "original_name": _obfuscate_name(name, self._xor_key or b""),
            "enc_name": enc_name,
            "size": total,
            "level": self.level,
            "created_at": time.time(),
            "note": note,
            "category": categorizer.category_of(name, self.category_rules),
        }
        eid = self.db.add_vault_entry(entry)
        entry["id"] = eid
        return entry

    class EncryptingSink:
        """流式加密写入器：download 引擎直接调用 write(chunk)，完成时 finalize()。"""
        def __init__(self, vault: "Vault", display_name: str, note: str = ""):
            if not vault.is_mounted():
                raise VaultError("隐私空间未挂载")
            self.vault = vault
            self.name = display_name
            self.note = note
            self.enc_name = secrets.token_hex(8) + ".enc"
            self.enc_path = vault.files_dir / self.enc_name
            self.size = 0
            self._f = open(self.enc_path, "wb")
            self._f.write(vault._stream_header())
            self._done = False

        def write(self, chunk: bytes):
            self.vault._write_chunk(self._f, chunk)
            self.size += len(chunk)

        def finalize(self) -> Dict[str, Any]:
            if self._done:
                return self._result
            self._done = True
            self._f.close()
            v = self.vault
            entry = {
                "original_name": _obfuscate_name(self.name, v._xor_key or b""),
                "enc_name": self.enc_name, "size": self.size,
                "level": v.level, "created_at": time.time(), "note": self.note,
                "category": categorizer.category_of(self.name, v.category_rules),
            }
            eid = v.db.add_vault_entry(entry)
            self._result = dict(entry, id=eid)
            return self._result

        def abort(self):
            if not self._done:
                self._done = True
                self._f.close()
                _secure_delete(self.enc_path)

    def extract(self, entry_id: int, dest_dir: Path) -> Path:
        """解密导出到指定目录，返回文件路径。"""
        if not self.is_mounted():
            raise VaultError("隐私空间未挂载")
        row = self.db.get_vault_entry(entry_id)
        if not row:
            raise VaultError("文件不存在")
        name = _deobfuscate_name(row["original_name"], self._xor_key or b"")
        enc_path = self.files_dir / row["enc_name"]
        if not enc_path.exists():
            raise VaultError("加密文件缺失")
        dest = Path(dest_dir) / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(enc_path, "rb") as fin, open(dest, "wb") as fout:
            hdr = fin.read(len(MAGIC) + 1)
            if not hdr.startswith(MAGIC):
                raise VaultError("文件格式无效")
            while True:
                pt = self._read_chunk(fin)
                if pt is None: break
                fout.write(pt)
        return dest

    def delete_entry(self, entry_id: int):
        row = self.db.get_vault_entry(entry_id)
        if row:
            enc_path = self.files_dir / row["enc_name"]
            _secure_delete(enc_path)
        self.db.delete_vault_entry(entry_id)

    def rename_entry(self, entry_id: int, new_name: str):
        """重命名隐私空间条目（仅改显示名，密文不变）。"""
        if not self.is_mounted():
            raise VaultError("隐私空间未挂载")
        new_name = (new_name or "").strip()
        if not new_name:
            raise VaultError("名称不能为空")
        obf = _obfuscate_name(new_name, self._xor_key or b"")
        cat = categorizer.category_of(new_name, self.category_rules)
        self.db.execute("UPDATE vault_index SET original_name=?, category=? WHERE id=?",
                        (obf, cat, entry_id))

    def list_entries(self) -> List[Dict[str, Any]]:
        if not self.is_mounted():
            return []
        rows = self.db.list_vault_entries()
        key = self._xor_key or b""
        for r in rows:
            r["display_name"] = _deobfuscate_name(r["original_name"], key)
        return rows

    # ---------- 密码 / 级别 / 销毁 ----------
    def change_password(self, new_password: str):
        if not self.is_mounted():
            raise VaultError("隐私空间未挂载")
        old_level = self.level
        old_xor = self._xor_key
        # 记录旧密钥，重新派生后逐文件重加密
        old_entries = self.db.list_vault_entries()
        tmp_dir = self.root / ("tmp_" + secrets.token_hex(4))
        tmp_dir.mkdir(parents=True, exist_ok=True)
        try:
            plain = {}
            for r in old_entries:
                name = _deobfuscate_name(r["original_name"], old_xor or b"")
                enc_path = self.files_dir / r["enc_name"]
                data = bytearray()
                with open(enc_path, "rb") as fin:
                    fin.read(len(MAGIC) + 1)
                    while True:
                        pt = self._read_chunk(fin)
                        if pt is None: break
                        data += pt
                plain[name] = bytes(data)
            # 重新派生
            self.salt = secrets.token_bytes(16)
            self.iterations = ITER_HIGH if old_level == VaultLevel.AES256.value else ITER_STANDARD
            self._derive_keys(new_password)
            verifier = self._encrypt_bytes(b"EDM_VAULT_CHECK" * 4)
            m = json.loads(self.meta_path.read_text(encoding="utf-8"))
            m["verifier"] = verifier.hex()
            m["salt"] = self.salt.hex(); m["iterations"] = self.iterations
            m["pin"] = bool(self.pin)
            self.meta_path.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
            # 重写文件
            for name, data in plain.items():
                enc_name = secrets.token_hex(8) + ".enc"
                enc_path = self.files_dir / enc_name
                with open(enc_path, "wb") as fout:
                    fout.write(self._stream_header())
                    for i in range(0, len(data), CHUNK_SIZE):
                        self._write_chunk(fout, data[i:i + CHUNK_SIZE])
                obf = _obfuscate_name(name, self._xor_key or b"")
                self.db.execute("UPDATE vault_index SET original_name=?, enc_name=? WHERE id=?", (obf, enc_name, r["id"]))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def change_level(self, new_level: str, password: str = ""):
        """切换加密级别：用当前密码解密全部文件后按新级别重新加密。"""
        if not self.is_mounted():
            raise VaultError("隐私空间未挂载")
        if new_level == self.level:
            return
        if not password:
            raise VaultError("切换加密强度需要当前密码")
        prev = (self._key, self._xor_key, self.level, self.iterations)
        # 1) 用当前级别验证密码
        try:
            self._derive_keys(password)
            m = json.loads(self.meta_path.read_text(encoding="utf-8"))
            verifier = bytes.fromhex(m.get("verifier", ""))
            if self._decrypt_bytes(verifier) != b"EDM_VAULT_CHECK" * 4:
                raise VaultError("密码错误")
        except Exception:
            self._key, self._xor_key, self.level, self.iterations = prev
            raise
        # 2) 用当前密钥解密全部文件
        entries = self.db.list_vault_entries()
        plain = []
        for r in entries:
            enc_path = self.files_dir / r["enc_name"]
            data = bytearray()
            with open(enc_path, "rb") as fin:
                fin.read(len(MAGIC) + 1)
                while True:
                    pt = self._read_chunk(fin)
                    if pt is None:
                        break
                    data += pt
            plain.append((r["id"], _deobfuscate_name(r["original_name"], self._xor_key or b""), bytes(data)))
        # 3) 按新级别重新派生密钥
        self.level = new_level
        self.iterations = ITER_HIGH if new_level == VaultLevel.AES256.value else ITER_STANDARD
        self._derive_keys(password)
        # 4) 重新加密，并逐条更新各自的索引记录
        for entry_id, name, data in plain:
            enc_name = secrets.token_hex(8) + ".enc"
            with open(self.files_dir / enc_name, "wb") as fout:
                fout.write(self._stream_header())
                for i in range(0, len(data), CHUNK_SIZE):
                    self._write_chunk(fout, data[i:i + CHUNK_SIZE])
            obf = _obfuscate_name(name, self._xor_key or b"")
            self.db.execute(
                "UPDATE vault_index SET original_name=?, enc_name=?, level=? WHERE id=?",
                (obf, enc_name, new_level, entry_id))
        # 5) 更新校验器与 meta
        verifier = self._encrypt_bytes(b"EDM_VAULT_CHECK" * 4)
        m = json.loads(self.meta_path.read_text(encoding="utf-8"))
        m["level"] = new_level
        m["iterations"] = self.iterations
        m["verifier"] = verifier.hex()
        self.meta_path.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
        # 6) 清理旧密文文件
        for r in entries:
            try:
                (self.files_dir / r["enc_name"]).unlink()
            except OSError:
                pass

    def destroy(self):
        """销毁隐私空间：多次覆写后删除目录与数据库索引。"""
        if self.files_dir and self.files_dir.exists():
            for f in self.files_dir.iterdir():
                _secure_delete(f)
            shutil.rmtree(self.files_dir, ignore_errors=True)
        if self.meta_path.exists():
            _secure_delete(self.meta_path, 1)
        self.db.clear_vault_entries()
        self._key = None; self._xor_key = None
        self.files_dir = None
