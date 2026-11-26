"""Worker: saca trabajos de la cola y los procesa con Blender y PrusaSlicer.

    python3 worker.py

Por cada trabajo:
  1. Blender (un proceso nuevo, sin interfaz) renderiza a render.png y/o
     exporta las mallas a modelo.stl.
  2. Si hay que imprimir, PrusaSlicer lamina modelo.stl -> modelo.gcode.
  3. Marca el trabajo como listo; si iba a imprimir, lo deja "pendiente" para
     que lo recoja el agente local.

Cada Blender corre en su propio proceso: bpy tiene estado global y no admite
hilos, y así un archivo que cuelga o revienta Blender no tumba el worker.
Para más paralelismo, arranca más workers: la cola reparte sin pisarse.
"""
import os
import shutil
import subprocess
import time
from pathlib import Path

import db

BLENDER = os.environ.get("BLENDER", "blender")
SLICER = os.environ.get("SLICER", "prusa-slicer")
PERFIL = os.environ.get("PERFIL_SLICER", str(Path(__file__).parent / "perfiles" / "generico_pla.ini"))
TIMEOUT = int(os.environ.get("TIMEOUT_S", "900"))
SCRIPT = Path(__file__).parent / "blender" / "procesar.py"


def ejecutar(cmd, carpeta, registro):
    with open(carpeta / registro, "ab") as log:
        log.write(("$ " + " ".join(map(str, cmd)) + "\n").encode())
        log.flush()
        r = subprocess.run(cmd, cwd=carpeta, stdout=log, stderr=subprocess.STDOUT, timeout=TIMEOUT)
    if r.returncode != 0:
        ultimas = (carpeta / registro).read_text(errors="replace").strip().splitlines()[-5:]
        raise RuntimeError(f"{Path(cmd[0]).name} falló (código {r.returncode}): " + " | ".join(ultimas))


def procesar(t):
    carpeta = db.carpeta(t["id"])
    op = t["opciones"]
    entrada = carpeta / t["archivo"]
    es_blend = entrada.suffix == ".blend"
    # Un STL subido ya sirve tal cual al slicer; para lo demás, Blender lo exporta.
    stl_directo = entrada.suffix == ".stl" and not op.get("objeto")
    necesita_stl = op["imprimir"] and not stl_directo

    if op["render"] or necesita_stl:
        cmd = [BLENDER, "-b"]
        cmd += [entrada] if es_blend else ["--factory-startup"]
        # --disable-autoexec: un .blend puede llevar scripts Python incrustados; no los ejecutamos.
        cmd += ["--disable-autoexec", "--python", SCRIPT, "--", "--entrada", entrada]
        if op["render"]:
            cmd += ["--render", carpeta / "render.png", "--ancho", str(op["ancho"]),
                    "--alto", str(op["alto"]), "--muestras", str(op["muestras"]), "--motor", op["motor"]]
        if necesita_stl:
            cmd += ["--stl", carpeta / "modelo.stl"]
        if op.get("objeto"):
            cmd += ["--objeto", op["objeto"]]
        ejecutar(cmd, carpeta, "blender.log")

    if op["imprimir"]:
        if stl_directo:
            shutil.copyfile(entrada, carpeta / "modelo.stl")
        ejecutar([SLICER, "--export-gcode", "--load", PERFIL, "--ensure-on-bed", "--center", *_centro_cama(),
                  "-o", carpeta / "modelo.gcode", carpeta / "modelo.stl"], carpeta, "slicer.log")


def _centro_cama():
    """Centro de la cama leído del perfil (bed_shape = 0x0,220x0,...)."""
    for linea in Path(PERFIL).read_text().splitlines():
        if linea.replace(" ", "").startswith("bed_shape="):
            puntos = [tuple(map(float, p.split("x"))) for p in linea.split("=", 1)[1].strip().split(",")]
            xs, ys = [p[0] for p in puntos], [p[1] for p in puntos]
            return [f"{(min(xs) + max(xs)) / 2:g},{(min(ys) + max(ys)) / 2:g}"]
    return []


def resumen_gcode(ruta):
    """Datos útiles que PrusaSlicer deja como comentarios al final del G-code."""
    claves = {"estimated printing time (normal mode)": "tiempo", "filament used [g]": "gramos",
              "filament used [mm]": "mm_filamento"}
    datos = {}
    with open(ruta, errors="replace") as f:
        for linea in f:
            if linea.startswith("; "):
                k, _, v = linea[2:].partition(" = ")
                if k in claves:
                    datos[claves[k]] = v.strip()
    partes = []
    if "tiempo" in datos:
        partes.append(f"Tiempo estimado: {datos['tiempo']}")
    if "gramos" in datos:
        metros = f" ({float(datos['mm_filamento']) / 1000:.2f} m)" if "mm_filamento" in datos else ""
        partes.append(f"Filamento: {datos['gramos']} g{metros}")
    return " · ".join(partes) or None


def bucle():
    print(f"Worker listo. Blender={BLENDER} Slicer={SLICER} Perfil={PERFIL}", flush=True)
    while True:
        t = db.reclamar("estado", "en_cola", "procesando")
        if t is None:
            time.sleep(1)
            continue
        inicio = time.time()
        print(f"[{t['id']}] procesando {t['opciones']}", flush=True)
        try:
            procesar(t)
            gcode = db.carpeta(t["id"]) / "modelo.gcode"
            detalle = resumen_gcode(gcode) if gcode.exists() else None
            db.actualizar(t["id"], estado="listo", detalle=detalle,
                          impresion="pendiente" if t["opciones"]["imprimir"] else "no")
            print(f"[{t['id']}] listo en {time.time() - inicio:.1f}s {detalle or ''}", flush=True)
        except subprocess.TimeoutExpired:
            db.actualizar(t["id"], estado="error", detalle=f"Superó el tiempo máximo ({TIMEOUT}s)")
        except Exception as e:  # el worker sigue vivo pase lo que pase
            db.actualizar(t["id"], estado="error", detalle=str(e)[:2000])
            print(f"[{t['id']}] error: {e}", flush=True)


if __name__ == "__main__":
    bucle()
