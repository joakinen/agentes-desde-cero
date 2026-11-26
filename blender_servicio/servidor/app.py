"""API web de Blender: subir un modelo, renderizarlo y (opcionalmente) imprimirlo.

    uvicorn app:app --host 0.0.0.0 --port 8000

Dos tipos de cliente, cada uno con su token:
  - Usuarios (API_TOKEN): crean trabajos y descargan resultados.
  - El agente local que vive junto a la impresora (AGENTE_TOKEN): recoge el
    G-code de los trabajos marcados para imprimir e informa de cómo fue.

La API no ejecuta Blender: solo encola. El trabajo pesado lo hace worker.py.
"""
import os
import re
import secrets
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

import db

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "index.html")

API_TOKEN = os.environ.get("API_TOKEN", "")
AGENTE_TOKEN = os.environ.get("AGENTE_TOKEN", "")
MAX_MB = int(os.environ.get("MAX_MB", "200"))
EXTENSIONES = {".blend", ".stl", ".obj", ".glb", ".gltf", ".ply"}

if not API_TOKEN or not AGENTE_TOKEN:
    raise SystemExit("Define API_TOKEN y AGENTE_TOKEN (p. ej. con: python3 -c 'import secrets; print(secrets.token_urlsafe(32))')")

app = FastAPI(title="Blender como servicio", version="0.1.0")


def _token(esperado):
    def comprobar(authorization: str = Header("")):
        if not secrets.compare_digest(authorization, f"Bearer {esperado}"):
            raise HTTPException(401, "Token incorrecto")
    return comprobar


usuario = Depends(_token(API_TOKEN))
agente = Depends(_token(AGENTE_TOKEN))


def _trabajo_o_404(id_trabajo):
    t = db.obtener(id_trabajo)
    if t is None:
        raise HTTPException(404, "No existe ese trabajo")
    return t


# ---------------------------------------------------------------- usuarios

@app.post("/trabajos", dependencies=[usuario], status_code=201)
async def crear_trabajo(
    archivo: UploadFile = File(..., description=".blend, .stl, .obj, .glb/.gltf o .ply"),
    render: bool = Form(True),
    imprimir: bool = Form(False),
    ancho: int = Form(1280, ge=16, le=7680),
    alto: int = Form(720, ge=16, le=4320),
    muestras: int = Form(32, ge=1, le=4096),
    motor: Literal["CYCLES", "BLENDER_EEVEE", "BLENDER_WORKBENCH"] = Form("CYCLES"),
    objeto: str | None = Form(None, description="Objeto a imprimir; por defecto, todas las mallas"),
):
    if not (render or imprimir):
        raise HTTPException(422, "Pide al menos render o imprimir")
    nombre = os.path.basename(archivo.filename or "")
    ext = os.path.splitext(nombre)[1].lower()
    if ext not in EXTENSIONES:
        raise HTTPException(422, f"Formato no soportado: {ext or '(sin extensión)'}")

    opciones = dict(render=render, imprimir=imprimir, ancho=ancho, alto=alto,
                    muestras=muestras, motor=motor, objeto=objeto or None)
    entrada = "entrada" + ext
    id_trabajo = db.crear(entrada, opciones)
    destino = db.carpeta(id_trabajo)
    destino.mkdir(parents=True)

    # Copia por bloques con límite de tamaño (no nos fiamos de Content-Length).
    leidos = 0
    with open(destino / entrada, "wb") as f:
        while bloque := await archivo.read(1 << 20):
            leidos += len(bloque)
            if leidos > MAX_MB << 20:
                db.actualizar(id_trabajo, estado="error", detalle=f"Archivo mayor de {MAX_MB} MB")
                raise HTTPException(413, f"Archivo mayor de {MAX_MB} MB")
            f.write(bloque)
    return db.obtener(id_trabajo)


@app.get("/trabajos", dependencies=[usuario])
def listar_trabajos(limite: int = 50):
    return db.listar(min(limite, 500))


@app.get("/trabajos/{id_trabajo}", dependencies=[usuario])
def ver_trabajo(id_trabajo: str):
    return _trabajo_o_404(id_trabajo)


@app.post("/trabajos/{id_trabajo}/imprimir", dependencies=[usuario])
def imprimir_trabajo(id_trabajo: str):
    """Manda a imprimir un trabajo ya laminado (p. ej. tras revisar el render)."""
    t = _trabajo_o_404(id_trabajo)
    if "modelo.gcode" not in t["archivos"]:
        raise HTTPException(409, "Este trabajo no tiene G-code: créalo con imprimir=true")
    if t["impresion"] in ("pendiente", "enviando"):
        raise HTTPException(409, "Ya está en la cola de impresión")
    db.actualizar(id_trabajo, impresion="pendiente")
    return db.obtener(id_trabajo)


def _archivo(id_trabajo, nombre):
    _trabajo_o_404(id_trabajo)
    if not re.fullmatch(r"[\w.-]+", nombre):
        raise HTTPException(400, "Nombre de archivo no válido")
    ruta = db.carpeta(id_trabajo) / nombre
    if not ruta.is_file():
        raise HTTPException(404, "Ese archivo no existe (¿el trabajo no ha terminado?)")
    return FileResponse(ruta, filename=nombre)


@app.get("/trabajos/{id_trabajo}/archivos/{nombre}", dependencies=[usuario])
def descargar(id_trabajo: str, nombre: str):
    return _archivo(id_trabajo, nombre)


# ---------------------------------------------------------------- agente local

class EstadoImpresion(BaseModel):
    impresion: Literal["enviada", "imprimiendo", "terminada", "error"]
    detalle: str | None = None


@app.post("/agente/siguiente", dependencies=[agente])
def siguiente_impresion():
    """El agente pregunta si hay algo que imprimir. 204 si no hay nada."""
    t = db.reclamar("impresion", "pendiente", "enviando")
    if t is None:
        return Response(status_code=204)
    return {"id": t["id"], "gcode": f"/agente/trabajos/{t['id']}/gcode", "opciones": t["opciones"]}


@app.get("/agente/trabajos/{id_trabajo}/gcode", dependencies=[agente])
def gcode_para_agente(id_trabajo: str):
    return _archivo(id_trabajo, "modelo.gcode")


@app.post("/agente/trabajos/{id_trabajo}/estado", dependencies=[agente])
def informar_estado(id_trabajo: str, estado: EstadoImpresion):
    _trabajo_o_404(id_trabajo)
    db.actualizar(id_trabajo, impresion=estado.impresion, detalle=estado.detalle)
    return db.obtener(id_trabajo)


@app.get("/", include_in_schema=False)
def pagina_web():
    """Página web sencilla. Es pública; los datos se piden con el token desde el navegador."""
    return FileResponse(WEB, media_type="text/html")


@app.get("/salud")
def salud():
    return {"ok": True}
