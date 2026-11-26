"""Controladores de impresora para el agente local.

Todos tienen la misma forma: enviar(ruta_gcode, nombre, iniciar) -> str con lo que pasó.
Añadir otra impresora (PrusaLink, Bambu Lab...) es escribir una clase más.
"""
import shutil
from pathlib import Path

import requests


class Carpeta:
    """Sin impresora: copia el G-code a una carpeta (una tarjeta SD, una carpeta
    vigilada por tu slicer...). Es el modo por defecto para probar."""

    def __init__(self, ruta):
        self.ruta = Path(ruta).expanduser()
        self.ruta.mkdir(parents=True, exist_ok=True)

    def enviar(self, gcode, nombre, iniciar):
        destino = self.ruta / nombre
        shutil.copyfile(gcode, destino)
        return f"copiado a {destino}"


class OctoPrint:
    """OctoPrint (habitual con Prusa, Creality, etc. en una Raspberry Pi).
    API key: OctoPrint > Settings > Application Keys."""

    def __init__(self, url, api_key):
        self.url, self.cabeceras = url.rstrip("/"), {"X-Api-Key": api_key}

    def enviar(self, gcode, nombre, iniciar):
        with open(gcode, "rb") as f:
            r = requests.post(f"{self.url}/api/files/local", headers=self.cabeceras, timeout=120,
                              files={"file": (nombre, f, "application/octet-stream")},
                              data={"select": "true", "print": "true" if iniciar else "false"})
        r.raise_for_status()
        return "subido a OctoPrint" + (" e iniciado" if iniciar else " (sin iniciar)")


class Moonraker:
    """Klipper con Mainsail o Fluidd (API Moonraker)."""

    def __init__(self, url, api_key=None):
        self.url = url.rstrip("/")
        self.cabeceras = {"X-Api-Key": api_key} if api_key else {}

    def enviar(self, gcode, nombre, iniciar):
        with open(gcode, "rb") as f:
            r = requests.post(f"{self.url}/server/files/upload", headers=self.cabeceras, timeout=120,
                              files={"file": (nombre, f, "application/octet-stream")},
                              data={"print": "true" if iniciar else "false"})
        r.raise_for_status()
        return "subido a Moonraker" + (" e iniciado" if iniciar else " (sin iniciar)")


def crear(tipo, url=None, api_key=None, carpeta=None):
    if tipo == "carpeta":
        return Carpeta(carpeta or "~/impresiones")
    if not url:
        raise SystemExit(f"La impresora {tipo} necesita --url")
    if tipo == "octoprint":
        if not api_key:
            raise SystemExit("OctoPrint necesita --api-key")
        return OctoPrint(url, api_key)
    if tipo == "moonraker":
        return Moonraker(url, api_key)
    raise SystemExit(f"Tipo de impresora desconocido: {tipo}")
