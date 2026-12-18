"""API keys and the spending guard for optional paid services. Keys are never printed, logged, written to a project or packed.

Every audio and video adapter goes through ``require_paid_ok`` before it runs: a provider that costs money needs the
player's --confirm-paid, and the saved interview decision (design/<id>/brief.json, budget.paid) wins over that flag.

Key lookup order: environment variable, then the operating system's credential store (Windows Credential Manager through
advapi32; elsewhere the ``keyring`` package when installed). ``dnfmodel secret set <service>`` reads the key from a hidden
prompt in the player's own terminal, so it never has to be pasted into a chat.
"""
from __future__ import annotations

import ctypes
import getpass
import os
import sys

from .common import UserError, env, read_json, read_jsonl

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


def store_enabled():
    """False when DNFMODEL_SECRET_STORE=off: only environment variables count (tests and shared machines)."""
    return os.environ.get("DNFMODEL_SECRET_STORE", "").strip().lower() not in ("off", "0", "no", "none", "false")


def _stored(service):
    if not store_enabled():
        return None
    try:
        return _store_get(service)
    except OSError:
        return None


def get(service):
    value = os.environ.get(_env_name(service))
    if value and value.strip():
        return value.strip()
    return _stored(service)


def status(service):
    name = _env_name(service)
    if os.environ.get(name, "").strip():
        return dict(service=service, configured=True, source=f"环境变量 {name}")
    stored = _stored(service)
    return dict(service=service, configured=bool(stored), source="系统凭据管理器" if stored else None)


def redact(text, *values):
    """Text with every given secret replaced, for messages that quote a service's reply."""
    text = str(text)
    for value in values:
        if value and len(value) >= 6:
            text = text.replace(value, "***")
    return text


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
    if not store_enabled():
        raise UserError("当前设置了 DNFMODEL_SECRET_STORE=off，不使用系统凭据管理器。请改用环境变量 " + SERVICES[service] + "。")
    _store_set(service, value)
    return dict(service=service, configured=True, source="系统凭据管理器")


def delete(service):
    _env_name(service)
    return dict(service=service, deleted=_store_delete(service))


# ---------------------------------------------------------------- paid-service guard


def paid_policy(design):
    """The player's saved decision about paid services: none, ask, cap or None (never asked), with the cap and spend."""
    brief = read_json(env.DESIGN / design / "brief.json", {}) or {}
    answers = brief.get("answers") or {}
    policy = (answers.get("budget.paid") or {}).get("value")
    cap = (answers.get("budget.cap_usd") or {}).get("value")
    spent = 0.0
    for row in read_jsonl(env.DESIGN / design / "costs.jsonl"):
        spent += _row_spend(row)
    return dict(policy=policy, cap_usd=float(cap) if cap not in (None, "") else None, spent_usd=round(spent, 4))


def _row_spend(row):
    """What one logged call may have cost, counted on the safe side for the cap: a billed amount when the bill is known,
    else the estimate once per attempt (a timed-out or failed request may still have been generated and charged, and every
    retry is another request), for failed calls as well."""
    try:
        if row.get("usd") not in (None, ""):
            return float(row["usd"])
        each = row.get("estimate_usd")
        if each in (None, ""):
            each = row.get("estimate_usd_if_charged")
        if each in (None, ""):
            return 0.0
        return float(each) * max(1, int(row.get("attempts") or 1))
    except (TypeError, ValueError):
        return 0.0


# How many requests the paid call that require_paid_ok just allowed may still make (with_retries stops before the next one
# would take the logged spend past the cap). None: no cap to keep (no cap set, or a call without an estimate is limited to
# one request by itself).
_ATTEMPT_BUDGET = {"left": None}


def require_paid_ok(design, project_id, provider, confirm_paid, estimate_usd=None, what="", confirm_no_estimate=False):
    """Refuse a paid call before any request, subprocess or key lookup. Returns the policy for the cost log.

    Order: budget.paid=none refuses whatever flags are given; then --confirm-paid is required; under budget.paid=cap
    the logged spend plus this call's estimate must stay within the cap, and a call without --estimate-usd is refused
    unless the player explicitly agreed to go without one (--confirm-no-estimate, recorded in the cost log note).
    """
    state = paid_policy(design)
    if state["policy"] == "none":
        raise UserError(f"玩家在需求里选了“不用付费服务”，所以不会调用 {provider}（{what or '付费生成'}）。"
                        f"--confirm-paid 不能代替这个决定。如果玩家亲口改主意，先运行 dnfmodel brief set {project_id} budget.paid=ask，"
                        "再在每次调用前说明费用并加 --confirm-paid。也可以不花钱：导入玩家自己的文件、用本机工具，或先做分镜和提示词。")
    capped = state["policy"] == "cap" and state["cap_usd"] is not None
    cost = f"，本次估计 {estimate_usd:g} 美元" if estimate_usd is not None else "，费用以服务商账单为准"
    if not confirm_paid:
        cap_hint = (f"玩家设了付费上限 {state['cap_usd']:g} 美元，还要加 --estimate-usd <本次估计美元> 才能核对上限。"
                    if capped and estimate_usd is None else "")
        raise UserError(f"{provider} 是付费方式{cost}{('（' + what + '）') if what else ''}。"
                        f"先告诉玩家预计花费，玩家同意后加 --confirm-paid 再运行。{cap_hint}")
    if capped:
        spent, cap = state["spent_usd"], state["cap_usd"]
        if spent >= cap or (estimate_usd is not None and spent + estimate_usd > cap):
            raise UserError(f"已记录的付费估算 {spent:g} 美元{('，加上本次 ' + format(estimate_usd, 'g') + ' 美元') if estimate_usd is not None else ''}"
                            f"会超过玩家设的上限 {cap:g} 美元。请玩家决定是否提高上限：dnfmodel brief set {project_id} budget.cap_usd=<新上限>。")
        if estimate_usd is None:
            if not confirm_no_estimate:
                raise UserError(f"玩家设了付费上限 {cap:g} 美元（已记录 {spent:g} 美元），这次 {provider} 调用{('（' + what + '）') if what else ''}"
                                "没有费用估算，无法核对上限，所以没有调用。先按服务商价格估算，告诉玩家后加 --estimate-usd <美元> 再运行。"
                                "确实无法估算、玩家明确同意这一次不估价也调用时，才加 --confirm-no-estimate。")
            state["note"] = f"玩家同意本次不估价调用（--confirm-no-estimate），未核对上限 {cap:g} 美元，以服务商账单为准。"
            _ATTEMPT_BUDGET["left"] = 1  # no estimate: never retry a call the cap cannot be checked against
        else:
            # every request may be billed: only as many as fit under the cap (at least the one just checked)
            _ATTEMPT_BUDGET["left"] = max(1, int((cap - spent) // estimate_usd + 1e-9)) if estimate_usd > 0 else None
        state["attempt_budget"] = _ATTEMPT_BUDGET["left"]
    else:
        _ATTEMPT_BUDGET["left"] = None
    return state


# ---------------------------------------------------------------- prices, retries and the cost log
#
# Shared by every paid adapter (audio and video). Prices and network settings are the player's, saved per machine in
# STATE/providers.json under "<kind>": {"prices": {"<provider>": {...}}, "net": {...}}. Nothing here knows a real
# service's price list: without a saved price there is no automatic estimate.

PRICE_KEYS = {"usd_per_1k_chars": "每千字符", "usd_per_call": "每次", "usd_per_second": "每秒"}
NET_DEFAULTS = dict(retries=2, timeout=120.0, backoff=2.0)
NET_LIMITS = dict(retries=(0, 5), timeout=(1.0, 3600.0), backoff=(0.0, 30.0))


def _providers(kind):
    return (read_json(env.STATE / "providers.json", {}) or {}).get(kind, {}) or {}


def prices(kind, provider):
    """The player's saved price for one provider, e.g. {"usd_per_1k_chars": 0.3}, or {}."""
    row = (_providers(kind).get("prices") or {}).get(provider) or {}
    return {k: float(v) for k, v in row.items() if k in PRICE_KEYS and v not in (None, "")}


def estimate(kind, provider, chars=0, seconds=0.0, calls=1):
    """(usd, how) from the saved price, or (None, why not). Never guesses a price."""
    price = prices(kind, provider)
    if not price:
        return None, f"没有保存 {provider} 的单价（dnfmodel media price {kind} {provider} ...），无法自动估价"
    usd = price.get("usd_per_1k_chars", 0) * (chars or 0) / 1000 + price.get("usd_per_call", 0) * calls \
        + price.get("usd_per_second", 0) * float(seconds or 0)
    parts = "、".join(f"{PRICE_KEYS[k]} {v:g} 美元" for k, v in price.items())
    return round(usd, 4), f"按玩家保存的单价（{parts}）估算"


def net_policy(kind):
    """Retries, per-attempt timeout (seconds) and backoff for one kind's services, clamped to sane limits."""
    saved = _providers(kind).get("net") or {}
    out = {}
    for key, default in NET_DEFAULTS.items():
        try:
            value = float(saved.get(key, default))
        except (TypeError, ValueError):
            value = default
        low, high = NET_LIMITS[key]
        out[key] = min(max(value, low), high)
    out["retries"] = int(out["retries"])
    return out


class ServiceError(UserError):
    """One failed call to an outside service. retryable: another attempt may help (timeouts, 429, 5xx)."""

    def __init__(self, message, retryable=False, retry_after=None, status=None, attempts=1):
        super().__init__(message)
        self.retryable, self.retry_after, self.status, self.attempts = retryable, retry_after, status, attempts


def with_retries(call, service, policy, sleep=None):
    """call(timeout) up to 1 + retries times. Only retryable ServiceErrors are retried; returns (result, attempts).

    The final error says how many attempts were made, that nothing was written, and that billing is the provider's call.
    """
    import time
    sleep = sleep or time.sleep
    total = policy["retries"] + 1
    # The budget belongs to the one call require_paid_ok just allowed: take it, so it never leaks into a later call.
    budget, _ATTEMPT_BUDGET["left"] = _ATTEMPT_BUDGET["left"], None
    capped = budget is not None and budget < total
    if capped:
        total = budget
    for attempt in range(1, total + 1):
        try:
            return call(policy["timeout"]), attempt
        except ServiceError as exc:
            if exc.retryable and attempt < total:
                wait = exc.retry_after if exc.retry_after is not None else policy["backoff"] * 2 ** (attempt - 1)
                sleep(min(max(float(wait), 0.0), 30.0))
                continue
            tail = ("为了不超过玩家设的付费上限，没有再重试（每次请求都可能计费）" if exc.retryable and capped else
                    "已经重试到上限" if exc.retryable else "这个错误重试也不会好，所以没有重试")
            raise ServiceError(f"{service} 调用失败（共尝试 {attempt} 次，{tail}）：{exc}。没有生成文件，工程没有改动。"
                               "这次是否收费以服务商账单为准。可以稍后再试，或改用玩家自己的文件导入。",
                               retryable=exc.retryable, status=exc.status, attempts=attempt) from exc
    raise AssertionError("unreachable")


def record_cost(design, kind, provider, ok, estimate_usd=None, estimate_how=None, attempts=1, **extra):
    """One line in design/<id>/costs.jsonl per paid call. Failed calls keep their estimate apart (estimate_usd_if_charged)
    because whether a failure is billed is only known from the provider's bill; the cap still counts it, once per attempt."""
    row = dict(kind=kind, provider=provider, status="ok" if ok else "failed", attempts=attempts, estimate_only=True,
               note="以服务商账单为准", **{k: v for k, v in extra.items() if v is not None})
    if estimate_usd is not None:
        row["estimate_usd" if ok else "estimate_usd_if_charged"] = float(estimate_usd)
    if estimate_how:
        row["estimate_how"] = estimate_how
    from .common import append_jsonl
    return append_jsonl(env.DESIGN / design / "costs.jsonl", row)


def costs_summary(design):
    rows = read_jsonl(env.DESIGN / design / "costs.jsonl")
    ok = [r for r in rows if r.get("status", "ok") == "ok"]
    failed = [r for r in rows if r.get("status") == "failed"]
    unestimated = [r for r in ok if r.get("estimate_usd") is None and r.get("usd") is None]
    state = paid_policy(design)
    return dict(rows=rows, calls=len(ok), failed=len(failed), unestimated=len(unestimated),
                estimated_usd=state["spent_usd"], policy=state["policy"], cap_usd=state["cap_usd"],
                note="全部是调用前的估算，实际以服务商账单为准。核对上限时按保守算法：失败和重试的请求也可能计费，每次请求都按估价计入。")
