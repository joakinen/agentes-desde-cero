"""Cola de trabajos en SQLite, compartida por la API y el worker.

Un trabajo tiene dos estados independientes:
  estado     en_cola -> procesando -> listo | error        (lo mueve el worker)
  impresion  no -> pendiente -> enviando -> enviada | error (lo mueve el agente local)
"""
import json
import os
import sqlite3
import time
import uuid
from pathlib import Path

DATOS = Path(os.environ.get("DATOS", "./datos")).resolve()
BD = DATOS / "trabajos.db"


def conexion():
    DATOS.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(BD, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("""CREATE TABLE IF NOT EXISTS trabajos (
        id TEXT PRIMARY KEY,
        creado REAL NOT NULL,
        actualizado REAL NOT NULL,
        archivo TEXT NOT NULL,
        opciones TEXT NOT NULL,
        estado TEXT NOT NULL DEFAULT 'en_cola',
        impresion TEXT NOT NULL DEFAULT 'no',
        detalle TEXT
    )""")
    return c


def carpeta(id_trabajo):
    return DATOS / "trabajos" / id_trabajo


def a_dict(fila):
    if fila is None:
        return None
    d = dict(fila)
    d["opciones"] = json.loads(d["opciones"])
    d["archivos"] = sorted(p.name for p in carpeta(d["id"]).glob("*") if p.is_file())
    return d


def crear(archivo, opciones):
    id_trabajo = uuid.uuid4().hex[:12]
    ahora = time.time()
    with conexion() as c:
        c.execute("INSERT INTO trabajos (id, creado, actualizado, archivo, opciones) VALUES (?,?,?,?,?)",
                  (id_trabajo, ahora, ahora, archivo, json.dumps(opciones)))
    return id_trabajo


def obtener(id_trabajo):
    with conexion() as c:
        return a_dict(c.execute("SELECT * FROM trabajos WHERE id=?", (id_trabajo,)).fetchone())


def listar(limite=50):
    with conexion() as c:
        filas = c.execute("SELECT * FROM trabajos ORDER BY creado DESC LIMIT ?", (limite,)).fetchall()
    return [a_dict(f) for f in filas]


def actualizar(id_trabajo, **campos):
    campos["actualizado"] = time.time()
    columnas = ", ".join(f"{k}=?" for k in campos)
    with conexion() as c:
        c.execute(f"UPDATE trabajos SET {columnas} WHERE id=?", (*campos.values(), id_trabajo))


def reclamar(columna, desde, hacia):
    """Toma atómicamente el trabajo más antiguo con columna=desde y lo pasa a hacia.

    Así varios workers (o agentes) pueden tirar de la misma cola sin pisarse.
    """
    assert columna in ("estado", "impresion")
    with conexion() as c:
        fila = c.execute(
            f"""UPDATE trabajos SET {columna}=?, actualizado=?
                WHERE id = (SELECT id FROM trabajos WHERE {columna}=? ORDER BY creado LIMIT 1)
                  AND {columna}=?
                RETURNING *""",
            (hacia, time.time(), desde, desde)).fetchone()
    return a_dict(fila)
