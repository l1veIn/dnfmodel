"""API keys for optional paid services. Never printed, logged, written to a project or packed.

Lookup order: environment variable, then the operating system's credential store (Windows Credential Manager through
advapi32; elsewhere the ``keyring`` package when installed). ``dnfmodel secret set <service>`` reads the key from a hidden
prompt in the player's own terminal, so it never has to be pasted into a chat.
"""
from __future__ import annotations

import ctypes
import getpass
import os
import sys

from .common import UserError

SERVICES = {"elevenlabs": "ELEVENLABS_API_KEY", "video": "DNFMODEL_VIDEO_API_KEY", "image": "DNFMODEL_IMAGE_API_KEY"}
TARGET = "dnfmodel:{}"


def _env_name(service):
    if service not in SERVICES:
        raise UserError(f"未知服务 {service}。可选：{'、'.join(SERVICES)}")
    return SERVICES[service]


if os.name == "nt":
    from ctypes import wintypes

    class _CREDENTIAL(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                    ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                    ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
                    ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
                    ("UserName", wintypes.LPWSTR)]

    _advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    _advapi.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_CREDENTIAL))]
    _advapi.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIAL), wintypes.DWORD]
    _advapi.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    _advapi.CredFree.argtypes = [ctypes.c_void_p]
    _GENERIC, _LOCAL_MACHINE = 1, 2

    def _store_get(service):
        pointer = ctypes.POINTER(_CREDENTIAL)()
        if not _advapi.CredReadW(TARGET.format(service), _GENERIC, 0, ctypes.byref(pointer)):
            return None
        try:
            cred = pointer.contents
            return ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize).decode("utf-16-le")
        finally:
            _advapi.CredFree(pointer)

    def _store_set(service, value):
        blob = value.encode("utf-16-le")
        buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        cred = _CREDENTIAL(Type=_GENERIC, TargetName=TARGET.format(service), CredentialBlobSize=len(blob),
                           CredentialBlob=ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)), Persist=_LOCAL_MACHINE,
                           UserName="dnfmodel", Comment="dnfmodel API key")
        if not _advapi.CredWriteW(ctypes.byref(cred), 0):
            raise UserError(f"无法写入 Windows 凭据管理器（错误 {ctypes.get_last_error()}）。")

    def _store_delete(service):
        return bool(_advapi.CredDeleteW(TARGET.format(service), _GENERIC, 0))
else:
    def _keyring():
        try:
            import keyring
            return keyring
        except ImportError:
            return None

    def _store_get(service):
        k = _keyring()
        return k.get_password("dnfmodel", service) if k else None

    def _store_set(service, value):
        k = _keyring()
        if not k:
            raise UserError("这台电脑没有系统密钥库。请改用环境变量 " + SERVICES[service] + "。")
        k.set_password("dnfmodel", service, value)

    def _store_delete(service):
        k = _keyring()
        if not k:
            return False
        try:
            k.delete_password("dnfmodel", service)
            return True
        except Exception:  # noqa: BLE001
            return False


def get(service):
    value = os.environ.get(_env_name(service))
    if value and value.strip():
        return value.strip()
    try:
        return _store_get(service)
    except OSError:
        return None


def status(service):
    name = _env_name(service)
    if os.environ.get(name, "").strip():
        return dict(service=service, configured=True, source=f"环境变量 {name}")
    try:
        stored = _store_get(service)
    except OSError:
        stored = None
    return dict(service=service, configured=bool(stored), source="系统凭据管理器" if stored else None)


def set_interactive(service, from_env=None):
    _env_name(service)
    if from_env:
        value = os.environ.get(from_env, "").strip()
        if not value:
            raise UserError(f"环境变量 {from_env} 为空。")
    else:
        if not sys.stdin.isatty():
            raise UserError("请在你自己的终端里运行这条命令，按提示粘贴密钥（输入时不会显示）。不要把密钥发到聊天里。")
        value = getpass.getpass(f"粘贴 {service} 的 API Key（不会显示，回车确认）：").strip()
    if len(value) < 8:
        raise UserError("密钥太短，未保存。")
    _store_set(service, value)
    return dict(service=service, configured=True, source="系统凭据管理器")


def delete(service):
    _env_name(service)
    return dict(service=service, deleted=_store_delete(service))
