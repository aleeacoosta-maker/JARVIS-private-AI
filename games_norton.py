import json
import os
import sys
import re
import shutil
import subprocess
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

try:
    import winreg
    HAS_WINREG = True
except ImportError:
    winreg = None  # type: ignore[assignment]
    HAS_WINREG = False

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False


def _hidden_startupinfo():
    if os.name != "nt":
        return None
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return si


def _open_uri(uri: str) -> bool:
    try:
        if os.name == "nt" and hasattr(os, "startfile"):
            os.startfile(uri)
            return True
        return bool(webbrowser.open(uri))
    except Exception:
        return False


def _reg_query_str(hive, subkey: str, value_name: str) -> str:
    if not HAS_WINREG:
        return ""
    try:
        with winreg.OpenKey(hive, subkey) as k:
            val, _ = winreg.QueryValueEx(k, value_name)
            return str(val or "").strip()
    except Exception:
        return ""


# --------------------------------------------------------------------------- #
# Steam & Epic Games
# --------------------------------------------------------------------------- #
def detect_game_platforms() -> dict[str, Any]:
    steam_exe = ""
    epic_exe = ""

    if HAS_WINREG:
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            cand = _reg_query_str(hive, r"SOFTWARE\Valve\Steam", "SteamExe")
            if cand and os.path.isfile(cand):
                steam_exe = cand
                break
            inst_dir = _reg_query_str(hive, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath")
            cand_inst = os.path.join(inst_dir, "steam.exe") if inst_dir else ""
            if cand_inst and os.path.isfile(cand_inst):
                steam_exe = cand_inst
                break

        epic_dir = _reg_query_str(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\WOW6432Node\EpicGames\Unreal Engine",
            "INSTALLDIR",
        )
        if epic_dir:
            for bin_sub in ("Binaries\\Win64\\EpicGamesLauncher.exe", "Binaries\\Win32\\EpicGamesLauncher.exe"):
                cand_epic = os.path.join(epic_dir, "Launcher", "Portal", bin_sub)
                if os.path.isfile(cand_epic):
                    epic_exe = cand_epic
                    break

    if not steam_exe:
        for p in (r"C:\Program Files (x86)\Steam\steam.exe", r"D:\Steam\steam.exe"):
            if os.path.isfile(p):
                steam_exe = p
                break
        if not steam_exe and os.name != "nt":
            steam_exe = shutil.which("steam") or ""

    if not epic_exe:
        for p in (
            r"C:\Program Files (x86)\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe",
            r"C:\Program Files (x86)\Epic Games\Launcher\Portal\Binaries\Win32\EpicGamesLauncher.exe",
            r"C:\Program Files\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe",
            r"D:\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe",
        ):
            if os.path.isfile(p):
                epic_exe = p
                break

    if sys.platform == "darwin":  # macOS: aplicaciones en /Applications o ~/Applications
        for base in ("/Applications", os.path.expanduser("~/Applications")):
            if not steam_exe and os.path.isdir(os.path.join(base, "Steam.app")):
                steam_exe = os.path.join(base, "Steam.app")
            if not epic_exe and os.path.isdir(os.path.join(base, "Epic Games Launcher.app")):
                epic_exe = os.path.join(base, "Epic Games Launcher.app")

    return {
        "steam_installed": bool(steam_exe),
        "steam_exe": steam_exe,
        "epic_installed": bool(epic_exe),
        "epic_exe": epic_exe,
    }


def list_installed_games() -> list[dict[str, Any]]:
    games: list[dict[str, Any]] = []
    info = detect_game_platforms()

    # 1. Bibliotecas de Steam
    if info["steam_installed"]:
        steam_root = Path(info["steam_exe"]).parent
        libs = [steam_root]
        vdf = steam_root / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            txt = vdf.read_text(encoding="utf-8", errors="ignore")
            for m in re.findall(r'"path"\s+"([^"]+)"', txt):
                p = Path(m.replace("\\\\", "\\"))
                if p.is_dir() and p not in libs:
                    libs.append(p)

        for lib in libs:
            sapps = lib / "steamapps"
            if not sapps.is_dir():
                continue
            for acf in sapps.glob("appmanifest_*.acf"):
                raw = acf.read_text(encoding="utf-8", errors="ignore")
                appid_m = re.search(r'"appid"\s+"(\d+)"', raw)
                name_m = re.search(r'"name"\s+"([^"]+)"', raw)
                size_m = re.search(r'"SizeOnDisk"\s+"(\d+)"', raw)
                state_m = re.search(r'"StateFlags"\s+"(\d+)"', raw)
                if appid_m and name_m:
                    gb = round(int(size_m.group(1)) / (1024 ** 3), 1) if size_m else 0.0
                    flags = int(state_m.group(1)) if state_m else 4
                    games.append({
                        "platform": "Steam",
                        "id": appid_m.group(1),
                        "name": name_m.group(1),
                        "size_gb": gb,
                        "drive": str(lib)[:2].upper() if os.name == "nt" else str(lib),
                        "downloading": flags != 4,
                    })

    # 2. Manifiestos de Epic Games
    manifests_dir = Path(r"C:\ProgramData\Epic\EpicGamesLauncher\Data\Manifests")
    if manifests_dir.is_dir():
        for item_f in manifests_dir.glob("*.item"):
            try:
                data = json.loads(item_f.read_text(encoding="utf-8", errors="ignore"))
                if data.get("DisplayName"):
                    games.append({
                        "platform": "Epic",
                        "id": str(data.get("AppName", "")),
                        "name": str(data["DisplayName"]),
                        "size_gb": round(float(data.get("InstallSize", 0)) / (1024 ** 3), 1),
                        "drive": str(data.get("InstallLocation", "C:"))[:2].upper(),
                        "downloading": False,
                    })
            except Exception:
                pass

    games.sort(key=lambda g: g["name"].lower())
    return games


def get_drives_free_space() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    roots: list[str] = []

    if HAS_PSUTIL:
        try:
            for part in psutil.disk_partitions(all=False):
                if "cdrom" not in part.opts.lower() and part.mountpoint:
                    roots.append(part.mountpoint)
        except Exception:
            pass

    if not roots:
        if os.name == "nt":
            roots = [f"{chr(code)}:\\" for code in range(ord("C"), ord("Z") + 1) if os.path.exists(f"{chr(code)}:\\")]
        else:
            roots = ["/"]

    seen = set()
    for root in roots:
        label = root[:2].upper() if os.name == "nt" else root
        if label in seen:
            continue
        seen.add(label)
        try:
            total, _, free = shutil.disk_usage(root)
            out.append({
                "drive": label,
                "free_gb": round(free / (1024 ** 3), 1),
                "total_gb": round(total / (1024 ** 3), 1),
            })
        except OSError:
            pass
    return out


def open_platform_or_search(platform: str, query: str = "", open_library: bool = False) -> str:
    plat = (platform or "steam").lower().strip()
    clean_q = (query or "").strip()
    encoded_q = quote_plus(clean_q)
    info = detect_game_platforms()

    if plat == "epic":
        if open_library and info["epic_installed"] and _open_uri("com.epicgames.launcher://apps"):
            return "Abriendo tu biblioteca en Epic Games."
        if clean_q:
            webbrowser.open(f"https://store.epicgames.com/es-ES/browse?q={encoded_q}")
            return f"Buscando {clean_q} en Epic Games Store."
        if info["epic_installed"]:
            try:
                subprocess.Popen([info["epic_exe"]])
                return "Abriendo Epic Games Launcher."
            except OSError:
                pass
        webbrowser.open("https://store.epicgames.com/")
        return "Abriendo Epic Games Store en el navegador."

    if open_library and info["steam_installed"] and _open_uri("steam://open/games"):
        return "Abriendo tu biblioteca de Steam."
    if clean_q:
        if info["steam_installed"] and _open_uri(f"steam://store/search/?term={encoded_q}"):
            return f"Buscando {clean_q} en Steam."
        webbrowser.open(f"https://store.steampowered.com/search/?term={encoded_q}")
        return f"Buscando {clean_q} en la tienda web de Steam."
    if info["steam_installed"]:
        try:
            subprocess.Popen([info["steam_exe"]])
            return "Abriendo Steam."
        except OSError:
            pass
    webbrowser.open("https://store.steampowered.com/")
    return "Abriendo Steam en el navegador."


def trigger_official_install(platform: str, app_id_or_name: str) -> tuple[bool, str]:
    """Lanza el diálogo oficial de instalación de Steam/Epic tras confirmación del usuario."""
    plat = (platform or "steam").lower().strip()
    target = str(app_id_or_name or "").strip()
    if plat == "steam" and target.isdigit():
        if _open_uri(f"steam://install/{target}"):
            return True, f"Asistente oficial de instalación iniciado en Steam (AppID {target})."
        return False, "No se pudo lanzar el protocolo steam://install."
    return True, open_platform_or_search(plat, query=target)


# --------------------------------------------------------------------------- #
# Norton Security
# --------------------------------------------------------------------------- #
def get_norton_status() -> dict[str, Any]:
    nav_exe = ""
    base_dirs = (
        r"C:\Program Files\Norton Security",
        r"C:\Program Files (x86)\Norton Security",
        r"C:\Program Files\Norton",
    )
    for base in base_dirs:
        if not os.path.isdir(base):
            continue
        for root, _, files in os.walk(base):
            for fn in files:
                if fn.lower() in ("navw32.exe", "nortonsecurity.exe"):
                    nav_exe = os.path.join(root, fn)
                    break
            if nav_exe:
                break
        if nav_exe:
            break

    service_running = False
    if os.name == "nt":
        try:
            out = subprocess.check_output(
                ["sc", "query", "NortonSecurity"],
                stderr=subprocess.DEVNULL,
                timeout=2,
                startupinfo=_hidden_startupinfo(),
            ).decode("utf-8", errors="ignore")
            service_running = "RUNNING" in out
        except Exception:
            pass

    return {
        "installed": bool(nav_exe) or service_running,
        "exe": nav_exe,
        "service_running": service_running,
    }


def open_or_scan_norton(quick_scan: bool = False) -> str:
    st = get_norton_status()
    if not st["installed"]:
        return "No se ha detectado Norton instalado en el equipo."
    if st["exe"]:
        args = [st["exe"], "/QUICK"] if quick_scan else [st["exe"]]
        try:
            subprocess.Popen(args)
            return "Iniciando análisis rápido en Norton." if quick_scan else "Abriendo Norton."
        except OSError as exc:
            return f"No se pudo iniciar Norton: {exc}"
    return "El servicio de protección de Norton está activo."
