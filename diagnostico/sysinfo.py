"""Inventario del equipo: fabricante, sistema, procesador, RAM, video y discos.

Cada sistema operativo tiene su propia forma de averiguarlo; todo está
protegido para que, si algo no se puede leer, simplemente quede como '?'.
"""

import json
import os
import platform
import plistlib
import re
import shutil
import time

from . import util
from .util import ES_MAC, ES_WINDOWS

BUS_WIN = {1: "SCSI", 2: "ATAPI", 3: "ATA", 4: "1394", 5: "SSA", 6: "Fibre Channel", 7: "USB",
           8: "RAID", 9: "iSCSI", 10: "SAS", 11: "SATA", 12: "SD", 13: "MMC", 14: "Virtual",
           15: "File Backed Virtual", 16: "Storage Spaces", 17: "NVMe"}
MEDIO_WIN = {0: "", 3: "HDD", 4: "SSD", 5: "SCM"}
SALUD_WIN = {0: "Healthy", 1: "Warning", 2: "Unhealthy", 5: "Unknown"}
TIPO_RAM_WIN = {20: "DDR", 21: "DDR2", 24: "DDR3", 26: "DDR4", 29: "LPDDR3", 30: "LPDDR4",
                34: "DDR5", 35: "LPDDR5"}


def _enum(valor, tabla):
    if valor is None:
        return ""
    if isinstance(valor, int):
        return tabla.get(valor, str(valor))
    s = str(valor)
    if s.isdigit():
        return tabla.get(int(s), s)
    return s


# =========================================================== Windows

_PS_INVENTARIO = r"""
$o = [ordered]@{}
try { $cs = Get-CimInstance Win32_ComputerSystem; $o.fabricante=$cs.Manufacturer; $o.modelo=$cs.Model; $o.ram_total=[int64]$cs.TotalPhysicalMemory } catch {}
try { $b = Get-CimInstance Win32_BIOS; $o.bios=$b.SMBIOSBIOSVersion; $o.serie=$b.SerialNumber } catch {}
try { $bb = Get-CimInstance Win32_BaseBoard; $o.placa = ("" + $bb.Manufacturer + " " + $bb.Product).Trim() } catch {}
try { $so = Get-CimInstance Win32_OperatingSystem; $o.so=$so.Caption; $o.so_build=$so.BuildNumber } catch {}
try { $o.so_display = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').DisplayVersion } catch {}
try { $o.cpu = @(Get-CimInstance Win32_Processor | ForEach-Object { [ordered]@{nombre=("" + $_.Name).Trim(); nucleos=$_.NumberOfCores; hilos=$_.NumberOfLogicalProcessors; mhz=$_.MaxClockSpeed} }) } catch {}
try { $o.dimms = @(Get-CimInstance Win32_PhysicalMemory | ForEach-Object { [ordered]@{slot=$_.DeviceLocator; capacidad=[int64]$_.Capacity; velocidad=$_.ConfiguredClockSpeed; velocidad_max=$_.Speed; fabricante=("" + $_.Manufacturer).Trim(); parte=("" + $_.PartNumber).Trim(); tipo=$_.SMBIOSMemoryType} }) } catch {}
try { $o.gpus = @(Get-CimInstance Win32_VideoController | ForEach-Object { [ordered]@{nombre=$_.Name; driver=$_.DriverVersion; pnp=$_.PNPDeviceID} }) } catch {}
try { $o.discos = @(Get-PhysicalDisk | ForEach-Object { [ordered]@{id=[string]$_.DeviceId; modelo=$_.FriendlyName; tam=[int64]$_.Size; bus=[string]$_.BusType; medio=[string]$_.MediaType; serie=("" + $_.SerialNumber).Trim(); salud=[string]$_.HealthStatus; estado=[string]($_.OperationalStatus -join ',')} }) } catch {}
try { $o.particiones = @(Get-Partition | Where-Object { $_.DriveLetter } | ForEach-Object { [ordered]@{letra=[string]$_.DriveLetter; disco=[string]$_.DiskNumber} }) } catch {}
try { $o.disco_sistema = [string](Get-Partition -DriveLetter ($env:SystemDrive.Substring(0,1)) | Select-Object -First 1).DiskNumber } catch {}
$o
"""


def _inventario_windows():
    d = util.powershell(_PS_INVENTARIO, timeout=90) or {}
    inv = _inv_vacio()
    eq = inv["equipo"]
    eq["fabricante"] = (d.get("fabricante") or "").strip()
    eq["modelo"] = (d.get("modelo") or "").strip()
    serie = (d.get("serie") or "").strip()
    if serie.lower() in ("", "default string", "to be filled by o.e.m.", "system serial number", "0"):
        serie = ""
    eq["serie"] = serie
    eq["placa_base"] = d.get("placa") or ""
    eq["bios"] = d.get("bios") or ""
    so = (d.get("so") or platform.platform()).strip()
    if d.get("so_display"):
        so += " " + d["so_display"]
    if d.get("so_build"):
        so += " (compilación %s)" % d["so_build"]
    eq["sistema"] = so

    cpus = util.como_lista(d.get("cpu"))
    if cpus:
        c = cpus[0]
        inv["cpu"].update(nombre=c.get("nombre") or platform.processor(),
                          nucleos=sum(int(x.get("nucleos") or 0) for x in cpus) or None,
                          hilos=sum(int(x.get("hilos") or 0) for x in cpus) or os.cpu_count(),
                          mhz_max=c.get("mhz"))
    inv["ram"]["visible"] = d.get("ram_total") or _ram_total_ctypes()
    mods = []
    for m in util.como_lista(d.get("dimms")):
        tipo = _enum(m.get("tipo"), TIPO_RAM_WIN)
        if tipo in ("0", "2", ""):
            tipo = ""
        mods.append({
            "slot": m.get("slot") or "",
            "capacidad": m.get("capacidad") or 0,
            "tipo": tipo,
            "velocidad": m.get("velocidad") or m.get("velocidad_max") or 0,
            "fabricante": m.get("fabricante") or "",
            "parte": m.get("parte") or "",
        })
    inv["ram"]["modulos"] = mods
    inv["ram"]["instalada"] = sum(int(m["capacidad"] or 0) for m in mods) or inv["ram"]["visible"]

    for g in util.como_lista(d.get("gpus")):
        nombre = (g.get("nombre") or "").strip()
        if not nombre or "Basic Display" in nombre or "Remote Display" in nombre:
            continue
        inv["gpus"].append({"nombre": nombre, "driver": g.get("driver") or ""})

    letras = {}
    for p in util.como_lista(d.get("particiones")):
        letras.setdefault(str(p.get("disco")), []).append(str(p.get("letra")) + ":")
    sistema = str(d.get("disco_sistema") if d.get("disco_sistema") is not None else "")
    letra_prog = os.path.splitdrive(util.RAIZ)[0].upper()
    for x in util.como_lista(d.get("discos")):
        did = str(x.get("id"))
        bus = _enum(x.get("bus"), BUS_WIN)
        medio = _enum(x.get("medio"), MEDIO_WIN)
        if medio in ("Unspecified", "0"):
            medio = ""
        inv["discos"].append({
            "id": did,
            "numero": int(did) if did.isdigit() else len(inv["discos"]),
            "modelo": (x.get("modelo") or "Disco").strip(),
            "tam": int(x.get("tam") or 0),
            "bus": bus,
            "tipo": "SSD" if bus == "NVMe" and not medio else medio,
            "serie": x.get("serie") or "",
            "sistema": did == sistema,
            "usb": bus in ("USB", "SD", "MMC"),
            "es_programa": did != sistema and letra_prog in [l.upper() for l in letras.get(did, [])],
            "letras": letras.get(did, []),
            "raw": r"\\.\PhysicalDrive%s" % did,
            "smart_dev": "/dev/pd%s" % did,
            "salud_so": _enum(x.get("salud"), SALUD_WIN),
        })
    return inv


def _ram_total_ctypes():
    try:
        import ctypes

        class MEMSTAT(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MEMSTAT()
        m.dwLength = ctypes.sizeof(MEMSTAT)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return int(m.ullTotalPhys)
    except Exception:
        return 0


# =========================================================== Linux

def _dmi(nombre):
    v = util.leer("/sys/class/dmi/id/" + nombre)
    if v.lower() in ("", "default string", "to be filled by o.e.m.", "system product name",
                     "system manufacturer", "not specified", "none", "0123456789"):
        return ""
    return v


def _inventario_linux():
    inv = _inv_vacio()
    eq = inv["equipo"]
    eq["fabricante"] = _dmi("sys_vendor")
    eq["modelo"] = _dmi("product_name")
    eq["serie"] = _dmi("product_serial")
    eq["placa_base"] = (" ".join(x for x in (_dmi("board_vendor"), _dmi("board_name")) if x)).strip()
    eq["bios"] = _dmi("bios_version")
    nombre_so = ""
    for linea in util.leer("/etc/os-release").splitlines():
        if linea.startswith("PRETTY_NAME="):
            nombre_so = linea.split("=", 1)[1].strip().strip('"')
    eq["sistema"] = "%s (núcleo %s)" % (nombre_so or "Linux", platform.release())

    # Procesador
    modelo, fisicos = "", set()
    pid = cid = None
    for linea in util.leer("/proc/cpuinfo").splitlines():
        if ":" not in linea:
            continue
        k, v = [s.strip() for s in linea.split(":", 1)]
        if k == "model name" and not modelo:
            modelo = v
        elif k == "Model" and not modelo:   # ARM (Raspberry, etc.)
            modelo = v
        elif k == "physical id":
            pid = v
        elif k == "core id":
            cid = v
            fisicos.add((pid, cid))
    if not modelo:
        out = util.salida(["lscpu"])
        m = re.search(r"Model name:\s*(.+)", out)
        modelo = m.group(1).strip() if m else platform.processor() or platform.machine()
    mhz = util.leer_int("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq")
    inv["cpu"].update(nombre=modelo, nucleos=len(fisicos) or None, hilos=os.cpu_count(),
                      mhz_max=int(mhz / 1000) if mhz else None)

    # RAM
    for linea in util.leer("/proc/meminfo").splitlines():
        if linea.startswith("MemTotal:"):
            inv["ram"]["visible"] = int(linea.split()[1]) * 1024
    inv["ram"]["modulos"] = _dimms_dmidecode()
    inv["ram"]["instalada"] = sum(m["capacidad"] for m in inv["ram"]["modulos"]) or inv["ram"]["visible"]

    # Video
    inv["gpus"] = _gpus_linux()

    # Discos
    inv["discos"] = _discos_linux()
    return inv


def _dimms_dmidecode():
    dmi = util.buscar_programa("dmidecode", ["/usr/sbin/dmidecode", "/sbin/dmidecode"])
    if not dmi or not util.es_admin():
        return []
    out = util.salida([dmi, "-t", "17"], timeout=20)
    mods = []
    for bloque in out.split("\n\n"):
        if "Memory Device" not in bloque:
            continue
        campos = {}
        for linea in bloque.splitlines():
            if ":" in linea:
                k, v = linea.split(":", 1)
                campos[k.strip()] = v.strip()
        tam = campos.get("Size", "")
        m = re.match(r"(\d+)\s*(MB|GB|TB)", tam)
        if not m:
            continue
        cap = int(m.group(1)) * {"MB": 1 << 20, "GB": 1 << 30, "TB": 1 << 40}[m.group(2)]
        vel = re.match(r"(\d+)", campos.get("Configured Memory Speed", "") or campos.get("Speed", ""))
        mods.append({
            "slot": campos.get("Locator", ""),
            "capacidad": cap,
            "tipo": campos.get("Type", ""),
            "velocidad": int(vel.group(1)) if vel else 0,
            "fabricante": campos.get("Manufacturer", ""),
            "parte": campos.get("Part Number", ""),
        })
    return mods


_VENDORS = {"0x10de": "NVIDIA", "0x1002": "AMD", "0x8086": "Intel", "0x1a03": "ASPEED",
            "0x15ad": "VMware", "0x1af4": "Virtio", "0x1234": "QEMU", "0x80ee": "VirtualBox"}


def _gpus_linux():
    gpus = []
    base = "/sys/bus/pci/devices"
    try:
        disp = sorted(os.listdir(base))
    except Exception:
        disp = []
    lspci = shutil.which("lspci")
    for dev in disp:
        clase = util.leer(os.path.join(base, dev, "class"))
        if not clase.startswith("0x03"):
            continue
        vendor = util.leer(os.path.join(base, dev, "vendor"))
        nombre = ""
        if lspci:
            out = util.salida([lspci, "-s", dev, "-mm"], timeout=10)
            partes = re.findall(r'"([^"]*)"', out)
            if len(partes) >= 3:
                nombre = (partes[1] + " " + partes[2]).replace(" Corporation", "")
                nombre = re.sub(r"\s+", " ", nombre)
        if not nombre:
            nombre = "%s (%s)" % (_VENDORS.get(vendor, "Placa de video"), util.leer(os.path.join(base, dev, "device")))
        driver = ""
        try:
            driver = os.path.basename(os.readlink(os.path.join(base, dev, "driver")))
        except Exception:
            pass
        version = ""
        if driver == "nvidia":
            version = util.leer("/sys/module/nvidia/version")
        elif driver:
            version = util.leer("/sys/module/%s/version" % driver)
        gpus.append({"nombre": nombre, "driver": (driver + " " + version).strip()})
    return gpus


def _discos_linux():
    discos = []
    out = util.salida(["lsblk", "-J", "-b", "-d", "-o", "NAME,MODEL,SIZE,TRAN,ROTA,TYPE,SERIAL,RM"], timeout=15)
    filas = []
    try:
        filas = json.loads(out).get("blockdevices", [])
    except Exception:
        # Sin lsblk: lo mínimo desde /sys/block
        for n in sorted(os.listdir("/sys/block")) if os.path.isdir("/sys/block") else []:
            filas.append({"name": n, "model": util.leer("/sys/block/%s/device/model" % n),
                          "size": (util.leer_int("/sys/block/%s/size" % n) or 0) * 512,
                          "rota": util.leer("/sys/block/%s/queue/rotational" % n) == "1",
                          "type": "disk", "rm": util.leer("/sys/block/%s/removable" % n) == "1",
                          "tran": "nvme" if n.startswith("nvme") else ""})
    raiz = _disco_de_montaje("/")
    prog = _disco_de_ruta(util.RAIZ)
    i = 0
    for f in filas:
        nombre = f.get("name") or ""
        if f.get("type") != "disk" or re.match(r"^(loop|zram|ram|sr|fd|md|dm-)", nombre):
            continue
        tam = int(f.get("size") or 0)
        if tam < 128 * 1000 * 1000:   # dispositivos virtuales diminutos
            continue
        tran = (f.get("tran") or "").lower()
        rota = f.get("rota") in (True, "1", 1)
        if tran == "nvme" or nombre.startswith("nvme"):
            bus = "NVMe"
        elif tran == "usb":
            bus = "USB"
        elif tran:
            bus = tran.upper()
        elif nombre.startswith("mmcblk"):
            bus = "MMC"
        else:
            bus = ""
        discos.append({
            "id": nombre,
            "numero": i,
            "modelo": (f.get("model") or "").strip() or nombre,
            "tam": tam,
            "bus": bus,
            "tipo": "HDD" if rota and bus not in ("NVMe", "USB", "MMC") else "SSD",
            "serie": (f.get("serial") or "").strip(),
            "sistema": nombre == raiz,
            "usb": bus in ("USB", "MMC") or f.get("rm") in (True, "1", 1),
            "es_programa": nombre == prog and nombre != raiz,
            "letras": [],
            "raw": "/dev/" + nombre,
            "smart_dev": "/dev/" + nombre,
            "salud_so": "",
        })
        i += 1
    return discos


def _disco_de_montaje(punto):
    src = util.salida(["findmnt", "-n", "-o", "SOURCE", punto]).strip()
    if not src:
        for linea in util.leer("/proc/self/mounts").splitlines():
            p = linea.split()
            if len(p) > 2 and p[1] == punto:
                src = p[0]
        if not src:
            return ""
    src = re.sub(r"\[.*\]$", "", src)  # btrfs: /dev/sda2[/@]
    out = util.salida(["lsblk", "-n", "-s", "-o", "NAME,TYPE", "-l", src])
    for linea in out.splitlines():
        p = linea.split()
        if len(p) == 2 and p[1] == "disk":
            return p[0]
    return ""


def _disco_de_ruta(ruta):
    mejor = ""
    for linea in util.leer("/proc/self/mounts").splitlines():
        p = linea.split()
        if len(p) > 2:
            mp = p[1].replace("\\040", " ")
            if (ruta == mp or ruta.startswith(mp.rstrip("/") + "/")) and len(mp) > len(mejor):
                mejor = mp
    return _disco_de_montaje(mejor) if mejor else ""


# =========================================================== macOS

def _plist(cmd, timeout=30):
    try:
        import subprocess
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)
        return plistlib.loads(p.stdout)
    except Exception:
        return {}


def _inventario_mac():
    inv = _inv_vacio()
    eq = inv["equipo"]
    try:
        sp = json.loads(util.salida(["system_profiler", "-json", "SPHardwareDataType", "SPSoftwareDataType",
                                     "SPDisplaysDataType", "SPMemoryDataType"], timeout=60) or "{}")
    except ValueError:
        sp = {}
    hw = (sp.get("SPHardwareDataType") or [{}])[0]
    sw = (sp.get("SPSoftwareDataType") or [{}])[0]
    eq["fabricante"] = "Apple"
    eq["modelo"] = ("%s (%s)" % (hw.get("machine_name", "Mac"), hw.get("machine_model", ""))).replace(" ()", "")
    eq["serie"] = hw.get("serial_number", "")
    eq["placa_base"] = hw.get("model_number", "")
    eq["bios"] = hw.get("boot_rom_version", "")
    eq["sistema"] = sw.get("os_version") or ("macOS " + platform.mac_ver()[0])

    marca = util.salida(["sysctl", "-n", "machdep.cpu.brand_string"]).strip() or hw.get("chip_type") or hw.get("cpu_type", "")
    nuc = util.salida(["sysctl", "-n", "hw.physicalcpu"]).strip()
    mhz = util.salida(["sysctl", "-n", "hw.cpufrequency_max"]).strip()
    inv["cpu"].update(nombre=marca, nucleos=int(nuc) if nuc.isdigit() else None, hilos=os.cpu_count(),
                      mhz_max=int(int(mhz) / 1e6) if mhz.isdigit() else None)

    memsize = util.salida(["sysctl", "-n", "hw.memsize"]).strip()
    inv["ram"]["visible"] = int(memsize) if memsize.isdigit() else 0
    mods = []
    for grupo in sp.get("SPMemoryDataType") or []:
        for m in grupo.get("_items") or []:
            t = re.match(r"([\d.]+)\s*(GB|MB)", m.get("dimm_size", ""))
            if not t:
                continue
            cap = int(float(t.group(1)) * (1 << 30 if t.group(2) == "GB" else 1 << 20))
            vel = re.match(r"(\d+)", m.get("dimm_speed", ""))
            mods.append({"slot": m.get("_name", ""), "capacidad": cap, "tipo": m.get("dimm_type", ""),
                         "velocidad": int(vel.group(1)) if vel else 0,
                         "fabricante": m.get("dimm_manufacturer", ""), "parte": m.get("dimm_part_number", "")})
    inv["ram"]["modulos"] = mods
    inv["ram"]["instalada"] = sum(m["capacidad"] for m in mods) or inv["ram"]["visible"]

    for g in sp.get("SPDisplaysDataType") or []:
        nombre = g.get("sppci_model") or g.get("_name") or "GPU"
        extra = g.get("sppci_cores")
        inv["gpus"].append({"nombre": nombre + (" (%s núcleos)" % extra if extra else ""),
                            "driver": g.get("spdisplays_metal", "") or g.get("spdisplays_mtlgpufamilysupport", "")})

    inv["discos"] = _discos_mac()
    return inv


def _discos_mac():
    lista = _plist(["diskutil", "list", "-plist", "physical"])
    enteros = lista.get("WholeDisks") or []
    raiz = _plist(["diskutil", "info", "-plist", "/"])
    sistema = ""
    for store in raiz.get("APFSPhysicalStores") or []:
        sistema = re.sub(r"s\d+$", "", store.get("APFSPhysicalStore", ""))
    if not sistema:
        sistema = raiz.get("ParentWholeDisk", "")
    prog = ""
    out = util.salida(["df", util.RAIZ]).splitlines()
    if len(out) > 1:
        m = re.match(r"/dev/(disk\d+)", out[1])
        prog = m.group(1) if m else ""
        if prog:
            info_prog = _plist(["diskutil", "info", "-plist", prog])
            for store in info_prog.get("APFSPhysicalStores") or []:
                prog = re.sub(r"s\d+$", "", store.get("APFSPhysicalStore", ""))
    discos = []
    for d in enteros:
        info = _plist(["diskutil", "info", "-plist", d])
        if not info:
            continue
        bus = info.get("BusProtocol", "")
        if bus in ("Disk Image",) or info.get("VirtualOrPhysical") == "Virtual":
            continue
        num = int(re.sub(r"\D", "", d) or 0)
        discos.append({
            "id": d,
            "numero": num,
            "modelo": info.get("MediaName") or info.get("IORegistryEntryName") or d,
            "tam": int(info.get("TotalSize") or info.get("Size") or 0),
            "bus": "NVMe" if bus in ("Apple Fabric", "PCI-Express", "PCI") and info.get("SolidState") else bus,
            "tipo": "SSD" if info.get("SolidState") else "HDD",
            "serie": "",
            "sistema": d == sistema,
            "usb": bus in ("USB", "Secure Digital") or not info.get("Internal", True),
            "es_programa": d == prog and d != sistema,
            "letras": [],
            "raw": "/dev/r" + d,
            "smart_dev": "/dev/" + d,
            "salud_so": info.get("SMARTStatus", ""),
        })
    return discos


# =========================================================== común

def _inv_vacio():
    return {
        "equipo": {"fabricante": "", "modelo": "", "serie": "", "placa_base": "", "bios": "",
                   "sistema": platform.platform(), "nombre_host": platform.node()},
        "cpu": {"nombre": platform.processor(), "nucleos": None, "hilos": os.cpu_count(), "mhz_max": None},
        "ram": {"instalada": 0, "visible": 0, "modulos": []},
        "gpus": [],
        "discos": [],
        "volumenes": [],
        "bateria": None,
    }


def volumenes():
    """Unidades montadas con su espacio libre."""
    vols = []
    if ES_WINDOWS:
        try:
            import ctypes
            mascara = ctypes.windll.kernel32.GetLogicalDrives()
            for i in range(26):
                if mascara & (1 << i):
                    letra = chr(65 + i) + ":\\"
                    tipo = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(letra))
                    if tipo not in (2, 3):  # extraíble o fijo
                        continue
                    try:
                        u = shutil.disk_usage(letra)
                        vols.append({"montaje": letra, "total": u.total, "libre": u.free})
                    except Exception:
                        pass
        except Exception:
            pass
    elif ES_MAC:
        for linea in util.salida(["df", "-k", "-P"]).splitlines()[1:]:
            p = linea.split(None, 5)
            if len(p) == 6 and p[0].startswith("/dev/") and (p[5] == "/" or p[5].startswith("/Volumes/")):
                vols.append({"montaje": p[5], "total": int(p[1]) * 1024, "libre": int(p[3]) * 1024})
    else:
        vistos = set()
        reales = ("ext2", "ext3", "ext4", "xfs", "btrfs", "vfat", "exfat", "ntfs", "ntfs3", "fuseblk",
                  "f2fs", "jfs", "reiserfs", "zfs", "bcachefs")
        for linea in util.leer("/proc/self/mounts").splitlines():
            p = linea.split()
            if len(p) < 3 or p[2] not in reales:
                continue
            if p[0] in vistos and p[2] != "zfs":
                continue
            mp = p[1].replace("\\040", " ")
            if mp.startswith(("/snap", "/boot/efi", "/var/lib/docker", "/run/")):
                continue
            vistos.add(p[0])
            try:
                u = shutil.disk_usage(mp)
                vols.append({"montaje": mp, "total": u.total, "libre": u.free})
            except Exception:
                pass
    return vols


_cache = {"inv": None, "t": 0}


def inventario(forzar=False):
    if _cache["inv"] is not None and not forzar:
        return _cache["inv"]
    try:
        if ES_WINDOWS:
            inv = _inventario_windows()
        elif ES_MAC:
            inv = _inventario_mac()
        else:
            inv = _inventario_linux()
    except Exception as e:  # nunca dejar la interfaz sin datos
        inv = _inv_vacio()
        inv["error"] = str(e)
    inv["volumenes"] = volumenes()
    try:
        from . import bateria
        inv["bateria"] = bateria.leer_bateria()
    except Exception:
        inv["bateria"] = None
    inv["discos"].sort(key=lambda d: d["numero"])
    _cache["inv"] = inv
    _cache["t"] = time.time()
    return inv


def nombre_equipo(inv):
    eq = inv["equipo"]
    fab = (eq.get("fabricante") or "").strip()
    mod = (eq.get("modelo") or "").strip()
    # "HP" + "HP Z1 Tower..." -> "HP Z1 Tower..." (muchos fabricantes repiten la marca en el modelo)
    if fab and mod and mod.lower().startswith(fab.split()[0].lower().rstrip(".,")):
        fab = ""
    txt = " ".join(p for p in (fab, mod) if p).strip()
    return txt or eq.get("nombre_host") or "Equipo"


def descripcion_disco(d):
    partes = [d["modelo"], util.tam_disco(d["tam"])]
    if d.get("tipo"):
        partes.append(d["tipo"])
    if d.get("bus"):
        partes.append(d["bus"])
    return " · ".join(partes)


def resumen(inv):
    """Líneas cortas para la tarjeta «Equipo» de la interfaz."""
    eq = inv["equipo"]
    cpu = inv["cpu"]
    lineas = [eq.get("sistema") or ""]
    lineas.append("Procesador: %s · RAM: %s" % (cpu.get("nombre") or "?", util.tam_ram(inv["ram"].get("instalada"))))
    if inv["gpus"]:
        lineas.append("Video: " + " · ".join(g["nombre"] for g in inv["gpus"]))
    if inv["discos"]:
        lineas.append("Discos: " + " · ".join("%s (%s%s)" % (d["modelo"], util.tam_disco(d["tam"]),
                                                               ", " + d["bus"] if d.get("bus") else "")
                                               for d in inv["discos"]))
    b = inv.get("bateria")
    if b and b.get("salud") is not None:
        lineas.append("Batería: %d %% de su capacidad original" % b["salud"])
    return lineas
