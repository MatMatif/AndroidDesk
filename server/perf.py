"""Mesures du PC pour AndroidDesk : processeur, carte graphique, mémoire, disques, réseau.

Les températures et ventilateurs viennent de sensors.json, écrit par la tâche
« AndroidDesk sondes » (voir sensors/). Sans elle, ces champs valent null.
"""
import collections
import ctypes
import json
import logging
import os
import subprocess
import threading
import time
from pathlib import Path

import psutil

SENSORS = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "AndroidDeskSensors" / "sensors.json"
NO_WINDOW = subprocess.CREATE_NO_WINDOW
HISTORY = 60  # secondes
GIB = 1024 ** 3
log = logging.getLogger("androiddesk")

# Informations qui ne changent pas : lues une fois au démarrage.
STATIC_PS = r"""
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$ram = @(Get-CimInstance Win32_PhysicalMemory)
$disks = @(Get-CimInstance Win32_DiskDrive | ForEach-Object {
    $letters = @($_ | Get-CimAssociatedInstance -ResultClassName Win32_DiskPartition |
        Get-CimAssociatedInstance -ResultClassName Win32_LogicalDisk | ForEach-Object DeviceID | Sort-Object)
    @{ index = $_.Index; model = $_.Model; size = $_.Size; letters = $letters } })
$types = @{}; Get-PhysicalDisk | ForEach-Object { $types[[string]$_.DeviceId] = [string]$_.MediaType }
@{ cpu = $cpu.Name.Trim(); cores = $cpu.NumberOfCores; threads = $cpu.NumberOfLogicalProcessors
   base_mhz = $cpu.MaxClockSpeed; ram_mts = $ram[0].ConfiguredClockSpeed; ram_sticks = $ram.Count
   disks = $disks; types = $types
   nics = @(Get-NetAdapter -Physical | ForEach-Object Name) } | ConvertTo-Json -Depth 4 -Compress
"""


class PerformanceInfo(ctypes.Structure):
    """PERFORMANCE_INFORMATION de Windows (les compteurs du Gestionnaire des tâches)."""
    _fields_ = [("cb", ctypes.c_ulong)] + [(n, ctypes.c_size_t) for n in (
        "CommitTotal", "CommitLimit", "CommitPeak", "PhysicalTotal", "PhysicalAvailable",
        "SystemCache", "KernelTotal", "KernelPaged", "KernelNonpaged", "PageSize")] + [
        (n, ctypes.c_ulong) for n in ("HandleCount", "ProcessCount", "ThreadCount")]


def windows_counters():
    info = PerformanceInfo()
    info.cb = ctypes.sizeof(info)
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(info), info.cb):
        return None
    return info


def read_sensors():
    """Liste des sondes, vide si le relevé est absent, illisible ou périmé."""
    try:
        data = json.loads(SENSORS.read_text("utf-8"))
        return data["sensors"] if time.time() - data["time"] < 15 else []
    except (OSError, ValueError, KeyError, TypeError):
        return []


def pick(sensors, kind, type_, *names):
    """Première sonde correspondant, dans l'ordre de préférence des noms."""
    found = [s for s in sensors if s["kind"].startswith(kind) and s["type"] == type_]
    for name in names:
        for s in found:
            if s["name"] == name:
                return s["value"]
    return None


def nvidia():
    fields = ("name,temperature.gpu,utilization.gpu,memory.used,memory.total,power.draw,power.limit,"
              "fan.speed,clocks.gr,clocks.mem,utilization.encoder,utilization.decoder,driver_version")
    try:
        r = subprocess.run(["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=5, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0 or not r.stdout.strip():
        return None

    def num(v):
        try:
            return float(v)
        except ValueError:  # « [N/A] »
            return None

    v = [x.strip() for x in r.stdout.splitlines()[0].split(",")]
    keys = ("temp", "load", "mem_used", "mem_total", "power", "power_limit",
            "fan", "clock", "mem_clock", "encoder", "decoder")
    out = {k: num(x) for k, x in zip(keys, v[1:12])}
    out.update(name=v[0].replace("NVIDIA GeForce ", ""), driver=v[12])
    return out


class Monitor(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.lock = threading.Lock()
        self.static = {}
        self.data = {}
        self.history = {k: collections.deque(maxlen=HISTORY) for k in ("cpu", "gpu", "ram", "down", "up")}
        self.gpu = None
        self.last = None  # (instant, compteurs disques, compteurs réseau)

    def load_static(self):
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + STATIC_PS],
                               capture_output=True, encoding="utf-8", timeout=40, creationflags=NO_WINDOW)
            self.static = json.loads(r.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            log.warning("informations matérielles indisponibles : %s", e)

    def run(self):
        self.load_static()
        psutil.cpu_percent(percpu=True)
        tick = 0
        while True:
            time.sleep(1)
            try:
                if tick % 2 == 0:
                    self.gpu = nvidia()
                self.sample()
            except Exception:  # la surveillance ne doit jamais s'arrêter
                log.exception("erreur de mesure")
                time.sleep(5)
            tick += 1

    def sample(self):
        now = time.time()
        cores = psutil.cpu_percent(percpu=True)
        cpu = sum(cores) / len(cores)
        mem = psutil.virtual_memory()
        sensors = read_sensors()
        disk_io = psutil.disk_io_counters(perdisk=True)
        net_io = psutil.net_io_counters(pernic=True)
        then, disk_then, net_then = self.last or (now - 1, disk_io, net_io)
        self.last = (now, disk_io, net_io)
        dt = max(now - then, 0.1)

        def rate(new, old, key, field):
            if key not in new or key not in old:
                return 0.0
            return max(0, getattr(new[key], field) - getattr(old[key], field)) / dt

        st = self.static
        info = windows_counters()
        page = info.PageSize if info else 0
        clocks = [s["value"] for s in sensors
                  if s["kind"] == "Cpu" and s["type"] == "Clock" and s["name"].startswith("Core #")
                  and "Effective" not in s["name"]]

        disks = []
        for d in sorted(st.get("disks", []), key=lambda d: (d["letters"] or ["~"])[0]):
            index = d["index"]
            key = f"PhysicalDrive{index}"
            volumes = []
            for letter in d["letters"]:
                try:
                    u = psutil.disk_usage(letter + "\\")
                except OSError:
                    continue
                volumes.append({"letter": letter, "used": u.used / GIB, "total": u.total / GIB})
            temps = [s for s in sensors if s["kind"] == "Storage" and s["type"] == "Temperature"
                     and s["id"].rsplit("/", 1)[-1] == str(index)
                     and s["name"] in ("Temperature", "Composite Temperature")]
            disks.append({
                "model": d["model"], "type": st.get("types", {}).get(str(index), ""), "volumes": volumes,
                "read": rate(disk_io, disk_then, key, "read_bytes"),
                "write": rate(disk_io, disk_then, key, "write_bytes"),
                "temp": temps[0]["value"] if temps else None,
            })

        stats, addrs = psutil.net_if_stats(), psutil.net_if_addrs()
        nics = []
        for name in st.get("nics", []):
            if name not in stats or not stats[name].isup:
                continue
            ip = next((a.address for a in addrs.get(name, []) if a.family.name == "AF_INET"), None)
            total = net_io.get(name)
            nics.append({
                "name": name, "speed": stats[name].speed, "ip": ip,
                "down": rate(net_io, net_then, name, "bytes_recv"),
                "up": rate(net_io, net_then, name, "bytes_sent"),
                "received": total.bytes_recv / GIB if total else 0,
                "sent": total.bytes_sent / GIB if total else 0,
            })

        gpu = dict(self.gpu) if self.gpu else None
        fans = [round(s["value"]) for s in sensors
                if s["kind"] == "SuperIO" and s["type"] == "Fan" and s["value"] > 0]
        igpu = pick(sensors, "GpuAmd", "Load", "D3D 3D", "GPU Core")

        data = {
            "cpu": {
                "name": st.get("cpu", "Processeur"), "load": cpu, "cores": cores,
                "temp": pick(sensors, "Cpu", "Temperature", "Core (Tctl/Tdie)", "CPU Package", "CCD1 (Tdie)"),
                "power": pick(sensors, "Cpu", "Power", "Package", "CPU Package"),
                "ghz": max(clocks) / 1000 if clocks else None,
                "base_ghz": (st.get("base_mhz") or 0) / 1000,
                "physical": st.get("cores"), "logical": st.get("threads"),
                "processes": info.ProcessCount if info else len(psutil.pids()),
                "threads": info.ThreadCount if info else None,
                "handles": info.HandleCount if info else None,
                "uptime": int(now - psutil.boot_time()),
                "fans": fans,
            },
            "gpu": gpu,
            "igpu": igpu,
            "ram": {
                "percent": mem.percent, "used": (mem.total - mem.available) / GIB, "total": mem.total / GIB,
                "available": mem.available / GIB,
                "cached": info.SystemCache * page / GIB if info else None,
                "commit": info.CommitTotal * page / GIB if info else None,
                "commit_limit": info.CommitLimit * page / GIB if info else None,
                "paged": info.KernelPaged * page / GIB if info else None,
                "nonpaged": info.KernelNonpaged * page / GIB if info else None,
                "mts": st.get("ram_mts"), "sticks": st.get("ram_sticks"),
            },
            "disks": disks,
            "nics": nics,
        }
        with self.lock:
            h = self.history
            h["cpu"].append(round(cpu, 1))
            h["gpu"].append(gpu["load"] or 0 if gpu else 0)
            h["ram"].append(mem.percent)
            h["down"].append(round(sum(n["down"] for n in nics)))
            h["up"].append(round(sum(n["up"] for n in nics)))
            self.data = data

    def summary(self):
        """Les quelques chiffres affichés dans la barre du haut."""
        with self.lock:
            d = self.data
        if not d:
            return None
        g = d["gpu"] or {}
        return {"cpu": d["cpu"]["load"], "cpu_temp": d["cpu"]["temp"],
                "gpu": g.get("load"), "gpu_temp": g.get("temp"), "ram": d["ram"]["percent"]}

    def full(self):
        with self.lock:
            return dict(self.data, history={k: list(v) for k, v in self.history.items()})


monitor = Monitor()
