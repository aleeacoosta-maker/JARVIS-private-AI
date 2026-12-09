import ctypes
import glob
import json
import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import numpy as np

import agenda_bridge as agb
import system_optimizer as sysopt

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False

ORB = 128
JS_KINDS = {"spec": "setSpec", "stats": "setStats", "apps": "renderApps", "forecast": "setForecast"}

_q = _hud = _orb = _dir = _shutdown = None
_apps: list[dict[str, Any]] = []
_fc: list[dict[str, Any]] = []
_last_fc = 0.0
_orb_visible = False
_lnk_cache: dict[str, tuple[float, bool]] = {}


def _cfg() -> dict[str, Any]:
    return agb.read_config()


def _save_cfg(k: str, v: Any) -> None:
    try:
        agb.update_config({k: v})
    except Exception:
        pass


def corner() -> tuple[int, int]:
    c = _cfg()
    if "orb_x" in c and "orb_y" in c:
        try:
            return int(c["orb_x"]), int(c["orb_y"])
        except (TypeError, ValueError):
            pass
    if os.name == "nt":
        try:
            u = ctypes.windll.user32
            return max(20, u.GetSystemMetrics(0) - ORB - 28), max(20, u.GetSystemMetrics(1) - ORB - 74)
        except Exception:
            pass
    return 1720, 860


def _apply_circular_mask() -> None:
    if os.name != "nt":
        return
    try:
        u32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        hwnd = u32.FindWindowW(None, "Jarvis Orb")
        if not hwnd:
            return

        rgn = gdi32.CreateEllipticRgn(3, 3, ORB - 3, ORB - 3)
        if rgn and not u32.SetWindowRgn(hwnd, rgn, True):
            gdi32.DeleteObject(rgn)

        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        LWA_COLORKEY = 0x00000001
        style = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        u32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED)
        u32.SetLayeredWindowAttributes(hwnd, 0x00010101, 255, LWA_COLORKEY)
    except Exception:
        pass


def setup(q, hud, orb, shortcuts_dir: str, shutdown_event=None) -> None:
    global _q, _hud, _orb, _dir, _shutdown, _orb_visible
    _q, _hud, _orb, _dir, _shutdown = q, hud, orb, shortcuts_dir, shutdown_event
    _orb_visible = False

    def _on_orb_loaded() -> None:
        _apply_circular_mask()
        try:
            _orb.hide()
        except Exception:
            pass

    orb.events.loaded += _on_orb_loaded
    orb.events.moved += lambda x, y: agb.update_config({"orb_x": int(x), "orb_y": int(y)})
    threading.Thread(target=_loop, daemon=True).start()


def send_orb(code: str) -> None:
    if _orb is None or not _orb_visible or (_shutdown is not None and _shutdown.is_set()):
        return
    try:
        _orb.evaluate_js(code)
    except Exception:
        pass


def orb_visible() -> bool:
    return bool(_orb_visible)


def send_orb_fn(fn_name: str, *args: Any) -> None:
    if _orb is None or not _orb_visible or (_shutdown is not None and _shutdown.is_set()):
        return
    encoded = ", ".join(json.dumps(a, ensure_ascii=False) for a in args)
    send_orb(f"if(typeof {fn_name}==='function') {fn_name}({encoded});")


def minimize() -> None:
    global _orb_visible
    _orb_visible = True
    try:
        if _orb is not None:
            _orb.show()
        _apply_circular_mask()
        if _hud is not None:
            _hud.hide()
    except Exception:
        pass


def restore() -> None:
    global _orb_visible
    _orb_visible = False
    try:
        if _hud is not None:
            _hud.show()
            _hud.restore()
        if _orb is not None:
            _orb.hide()
    except Exception:
        pass


def close() -> None:
    global _orb_visible
    _orb_visible = False
    for w in (_orb, _hud):
        try:
            if w is not None:
                w.destroy()
        except Exception:
            pass


def resend() -> None:
    if _q and (_shutdown is None or not _shutdown.is_set()):
        _q.put(("apps", _apps))
        _q.put(("forecast", _fc))


def spectrum(x: np.ndarray) -> list[float]:
    if len(x) < 128:
        return [0.0] * 16
    w = np.abs(np.fft.rfft(x * np.hanning(len(x))))[1:180]
    bins = np.array_split(w, 16)
    return [round(float(min(1.0, np.sqrt(b.mean()) * 1.45)), 3) for b in bins]


def _resolve_lnk_target(lnk_path: str) -> str:
    if os.name != "nt" or not lnk_path.lower().endswith(".lnk"):
        return lnk_path
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        escaped = lnk_path.replace("'", "''")
        ps_cmd = f"(New-Object -ComObject WScript.Shell).CreateShortcut('{escaped}').TargetPath"
        res = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            timeout=2,
            stderr=subprocess.DEVNULL,
            startupinfo=si,
        )
        return res.decode("utf-8", errors="ignore").strip() or lnk_path
    except Exception:
        return lnk_path


def _extract_url_shortcut(url_file: str) -> str:
    try:
        txt = Path(url_file).read_text(encoding="utf-8", errors="ignore")
        for line in txt.splitlines():
            if line.strip().upper().startswith("URL="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def _is_shortcut_valid(path: str) -> bool:
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        _lnk_cache.pop(path, None)
        return False

    cached = _lnk_cache.get(path)
    if cached is not None and cached[0] == mtime:
        return cached[1]

    low = path.lower()
    if low.endswith(".lnk"):
        if os.name != "nt":
            valid = True
        else:
            target = _resolve_lnk_target(path)
            valid = True if (not target or target.startswith(("shell:", "ms-"))) else os.path.exists(target)
    elif low.endswith(".url"):
        valid = bool(_extract_url_shortcut(path)) or os.path.isfile(path)
    else:
        valid = os.path.isfile(path)

    _lnk_cache[path] = (mtime, valid)
    return valid


def _scan() -> list[dict[str, Any]]:
    if not _dir or not os.path.isdir(_dir):
        return []
    out: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for ext in ("*.lnk", "*.url", "*.exe"):
        for p in glob.glob(os.path.join(_dir, "**", ext), recursive=True):
            seen_paths.add(p)
            name = os.path.splitext(os.path.basename(p))[0]
            out.append({"name": name, "path": p, "broken": not _is_shortcut_valid(p)})

    for stale in list(_lnk_cache.keys()):
        if stale not in seen_paths:
            del _lnk_cache[stale]

    out.sort(key=lambda a: a["name"].lower())
    return out[:20]


def launch(name: str) -> bool:
    for a in _apps:
        if a["name"] == name:
            p = a["path"]
            if not _is_shortcut_valid(p):
                return False
            try:
                if os.name == "nt" and hasattr(os, "startfile"):
                    os.startfile(p)
                    return True
                if p.lower().endswith(".url"):
                    u = _extract_url_shortcut(p)
                    if u:
                        return bool(webbrowser.open(u))
                opener_cmd = "open" if sys.platform == "darwin" else "xdg-open"
                subprocess.Popen([opener_cmd, p])
                return True
            except Exception:
                return False
    return False


def _forecast() -> None:
    global _fc, _last_fc
    if time.time() - _last_fc < 1800 and _fc:
        return
    try:
        url = (
            "https://api.open-meteo.com/v1/forecast?latitude=36.7781&longitude=-6.3515"
            "&daily=weather_code,temperature_2m_max,temperature_2m_min&timezone=Europe%2FMadrid&forecast_days=5"
        )
        with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=5) as r:
            d = json.loads(r.read().decode("utf-8", errors="ignore")).get("daily", {})
        _fc = [
            {"d": dt, "c": c, "max": round(mx), "min": round(mn)}
            for dt, c, mx, mn in zip(
                d.get("time", []),
                d.get("weather_code", []),
                d.get("temperature_2m_max", []),
                d.get("temperature_2m_min", []), strict=False,
            )
        ]
        _last_fc = time.time()
        if _q and (_shutdown is None or not _shutdown.is_set()):
            _q.put(("forecast", _fc))
    except Exception:
        pass


def _loop() -> None:
    global _apps
    n0 = psutil.net_io_counters() if HAS_PSUTIL else None
    t0 = time.time()
    tick = 0
    if os.name == "nt":
        drive_root = (os.path.splitdrive(os.path.abspath(__file__))[0] or "C:") + "\\"
    else:
        drive_root = Path(__file__).resolve().anchor or "/"

    while _shutdown is None or not _shutdown.is_set():
        if tick % 4 == 0:
            new_apps = _scan()
            if new_apps != _apps:
                _apps = new_apps
                if _q:
                    _q.put(("apps", _apps))
            _forecast()

        if HAS_PSUTIL and _q:
            try:
                dk = psutil.disk_usage(drive_root)
                n1 = psutil.net_io_counters()
                dt = max(0.1, time.time() - t0)
                up = (n1.bytes_sent - n0.bytes_sent) / 1024 / dt if n0 else 0.0
                dn = (n1.bytes_recv - n0.bytes_recv) / 1024 / dt if n0 else 0.0
                n0, t0 = n1, time.time()

                payload: dict[str, Any] = {
                    "disk": round(dk.percent),
                    "free": round(dk.free / (1024 ** 3), 1),
                    "up": round(up, 1),
                    "down": round(dn, 1),
                }
                if tick % 2 == 0:
                    payload["gpu"] = sysopt.get_gpu_telemetry()
                _q.put(("stats", payload))
            except Exception:
                pass

        tick += 1
        time.sleep(1.5)
