"""Agente local: vive en tu red, junto a la impresora, y tira del servicio en la nube.

    python3 agente.py --servidor https://mi-servicio.ejemplo --impresora carpeta

¿Por qué "tira" en vez de que la nube "empuje"? Porque la impresora está detrás
de tu router: desde internet no se puede llegar a ella (y es mejor así). El
agente solo hace peticiones salientes, así que no hay que abrir puertos.

Por seguridad, por defecto SUBE el G-code a la impresora pero NO arranca la
impresión: alguien tiene que comprobar que la cama está libre. Con --iniciar
arranca sola; con --confirmar pregunta en la terminal antes de cada trabajo.
"""
import argparse
import os
import tempfile
import time

import requests

import impresoras


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--servidor", default=os.environ.get("SERVIDOR", "http://localhost:8000"))
    p.add_argument("--token", default=os.environ.get("AGENTE_TOKEN"), help="o variable AGENTE_TOKEN")
    p.add_argument("--impresora", choices=["carpeta", "octoprint", "moonraker"], default="carpeta")
    p.add_argument("--url", help="URL de OctoPrint/Moonraker en tu red, p. ej. http://192.168.1.50")
    p.add_argument("--api-key", default=os.environ.get("IMPRESORA_API_KEY"))
    p.add_argument("--carpeta", help="Destino para --impresora carpeta (por defecto ~/impresiones)")
    p.add_argument("--iniciar", action="store_true", help="Arrancar la impresión al subirla")
    p.add_argument("--confirmar", action="store_true", help="Preguntar antes de enviar cada trabajo")
    p.add_argument("--intervalo", type=float, default=5, help="Segundos entre consultas")
    p.add_argument("--una-vez", action="store_true", help="Procesar lo pendiente y salir")
    a = p.parse_args()
    if not a.token:
        raise SystemExit("Falta el token del agente (--token o AGENTE_TOKEN)")

    impresora = impresoras.crear(a.impresora, a.url, a.api_key, a.carpeta)
    sesion = requests.Session()
    sesion.headers["Authorization"] = f"Bearer {a.token}"
    servidor = a.servidor.rstrip("/")
    print(f"Agente escuchando {servidor} -> {a.impresora}", flush=True)

    def informar(id_trabajo, impresion, detalle=None):
        sesion.post(f"{servidor}/agente/trabajos/{id_trabajo}/estado",
                    json={"impresion": impresion, "detalle": detalle}, timeout=30).raise_for_status()

    while True:
        try:
            r = sesion.post(f"{servidor}/agente/siguiente", timeout=30)
            r.raise_for_status()
        except requests.RequestException as e:
            print(f"Servidor no disponible ({e}); reintento en {a.intervalo}s", flush=True)
            time.sleep(a.intervalo)
            continue

        if r.status_code == 204:
            if a.una_vez:
                return
            time.sleep(a.intervalo)
            continue

        trabajo = r.json()
        id_trabajo = trabajo["id"]
        print(f"[{id_trabajo}] trabajo de impresión recibido", flush=True)
        try:
            if a.confirmar and input(f"¿Enviar {id_trabajo} a la impresora? [s/N] ").strip().lower() != "s":
                informar(id_trabajo, "error", "Rechazado en el agente local")
                continue
            with tempfile.TemporaryDirectory() as tmp:
                ruta = os.path.join(tmp, f"{id_trabajo}.gcode")
                with sesion.get(servidor + trabajo["gcode"], stream=True, timeout=120) as g:
                    g.raise_for_status()
                    with open(ruta, "wb") as f:
                        for bloque in g.iter_content(1 << 20):
                            f.write(bloque)
                resultado = impresora.enviar(ruta, f"blender_{id_trabajo}.gcode", a.iniciar)
            informar(id_trabajo, "imprimiendo" if a.iniciar and a.impresora != "carpeta" else "enviada", resultado)
            print(f"[{id_trabajo}] {resultado}", flush=True)
        except Exception as e:
            print(f"[{id_trabajo}] error: {e}", flush=True)
            try:
                informar(id_trabajo, "error", str(e)[:500])
            except requests.RequestException:
                pass


if __name__ == "__main__":
    main()
