"""
10 - Del reactivo al autónomo: el vigilante de expedientes.

Hasta aquí todos los agentes esperan una pregunta y paran. Este NO espera:
arranca solo (lo dispararía un cron, un timer o un evento), persigue una META
en lugar de una tarea ("avisar de expedientes que llevan demasiado tiempo
abiertos") y la descompone en pasos (consultar la fecha, listar abiertos,
calcular antigüedades, filtrar). Devuelve un BORRADOR de aviso que un humano
revisa antes de enviar.

Lo que ESTE script DEMUESTRA:
  - iniciativa proactiva (no necesita usuario para arrancar)
  - meta en lugar de tarea (el modelo elige los pasos)
  - cadena de herramientas distintas (fecha + buscar + calcular)
  - guardarraíles del §12 técnico: SOLO LECTURA, salida = borrador
    (no envío automático), max_turnos, catálogo acotado

Lo que ESTE script DEJA FUERA y haría falta para producción:
  - scheduler real (aquí: ejecución única; en producción: cron, systemd timer,
    Celery beat, GitHub Actions schedule, etc.)
  - capa de evaluación del borrador (LLM-as-judge, reglas de sanity, métricas)
  - puerta de aprobación humana con UI, SLA y trazabilidad de la revisión
  - registro estructurado (aquí: print; en producción: logging + persistencia)
  - presupuesto de coste (tokens por ejecución, frecuencia, alertas)
  - reintentos, observabilidad, alertas en fallo
  - todo lo que separa una demo de un workflow agéntico fiable
    (ver lecturas adversariales: arihantdeva contra el tool calling como
    base de producción).

Para envolverlo en un scheduler básico (ejemplo):
    import time
    while True:
        vigilar(umbral_dias=180)
        time.sleep(24 * 60 * 60)   # cada 24 h

Requisitos:
  - .venv/bin/python crear_expedientes_db.py    (crea la BD de demo)
  - Ollama corriendo con qwen2.5:14b-instruct-q4_K_M

Lo que pones en marcha: este agente arranca solo y persigue una meta
que él mismo descompone. Lo que impide que haga daño no es que se porte bien: es
que su catálogo es de SOLO LECTURA y, por construcción, no puede borrar ni enviar.
Esa imposibilidad la decides tú. El día que le añadas una herramienta de
escritura, alguien tendrá que poder deshacer lo que decida.
"""

import ast
import json
import operator
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import ollama

MODELO = "qwen2.5:14b-instruct-q4_K_M"
DB = Path(__file__).parent / "expedientes.db"

ESTADOS = ["abierto", "en_tramite", "cerrado", "archivado"]
TIPOS = ["inspeccion", "licencia", "incidente", "sancion"]


# --- Herramientas (SOLO LECTURA) -----------------------------------------------
# Decisión deliberada: el catálogo no incluye herramientas de escritura.
# El agente puede observar, contar y proponer; no puede enviar, modificar ni
# borrar. La salida del bucle es un texto para revisión humana.

def _conectar():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


def buscar_expedientes(estado: str = None, tipo: str = None,
                       anio: int = None, responsable: str = None,
                       limite: int = 50) -> str:
    sql = ("SELECT codigo, titulo, tipo, estado, fecha_apertura, responsable "
           "FROM expedientes WHERE 1=1")
    params = []
    if estado:
        sql += " AND estado = ?";        params.append(estado)
    if tipo:
        sql += " AND tipo = ?";          params.append(tipo)
    if anio:
        sql += " AND fecha_apertura LIKE ?"; params.append(f"{anio}-%")
    if responsable:
        sql += " AND responsable LIKE ?"; params.append(f"%{responsable}%")
    sql += " ORDER BY fecha_apertura ASC LIMIT ?"; params.append(min(int(limite), 100))

    con = _conectar()
    filas = con.execute(sql, params).fetchall()
    con.close()
    if not filas:
        return "No se encontraron expedientes con esos criterios."
    return "\n".join(
        f"{f['codigo']} | {f['estado']} | {f['tipo']} | {f['fecha_apertura']} | "
        f"{f['responsable']} | {f['titulo']}"
        for f in filas
    )


def fecha_y_hora() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
    ast.USub: operator.neg,
}

def _eval(nodo):
    if isinstance(nodo, ast.Constant):
        return nodo.value
    if isinstance(nodo, ast.BinOp):
        return _OPS[type(nodo.op)](_eval(nodo.left), _eval(nodo.right))
    if isinstance(nodo, ast.UnaryOp):
        return _OPS[type(nodo.op)](_eval(nodo.operand))
    raise ValueError("expresión no permitida")

def calcular(expresion: str) -> str:
    try:
        return str(_eval(ast.parse(expresion, mode="eval").body))
    except Exception as e:
        return f"Error al calcular '{expresion}': {e}"


FUNCIONES = {
    "buscar_expedientes": buscar_expedientes,
    "fecha_y_hora": fecha_y_hora,
    "calcular": calcular,
}

TOOLS = [
    {"type": "function", "function": {
        "name": "buscar_expedientes",
        "description": "Lista expedientes con filtros opcionales (estado, tipo, año, "
                       "responsable). Devuelve un resumen por línea. Solo lectura.",
        "parameters": {"type": "object", "properties": {
            "estado": {"type": "string", "enum": ESTADOS},
            "tipo": {"type": "string", "enum": TIPOS},
            "anio": {"type": "integer", "description": "Año de apertura, ej. 2025."},
            "responsable": {"type": "string"},
            "limite": {"type": "integer", "description": "Máximo de resultados (por defecto 50)."},
        }}}},
    {"type": "function", "function": {
        "name": "fecha_y_hora",
        "description": "Fecha y hora actuales del sistema. Úsala para saber 'hoy' "
                       "antes de calcular antigüedades.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "calcular",
        "description": "Evalúa expresiones aritméticas (+,-,*,/,**,%). Úsala SIEMPRE "
                       "para cálculos numéricos, en lugar de calcular tú mismo. Para "
                       "días entre dos fechas, convierte cada fecha a número de días "
                       "(p. ej. (2026 - año) * 365 + ...) o pide la fecha en formato "
                       "que puedas restar.",
        "parameters": {"type": "object",
                       "properties": {"expresion": {"type": "string"}},
                       "required": ["expresion"]}}},
]


# --- System prompt: declara la META, el procedimiento y los guardarraíles ------

SYSTEM_TPL = """Eres el vigilante diario del registro de expedientes.

META: identificar expedientes que llevan ABIERTOS más de {umbral_dias} días y
producir un BORRADOR de aviso para que un humano lo revise antes de enviar.

Procedimiento esperado:
1. Consulta fecha_y_hora para saber la fecha de hoy.
2. Lista los expedientes con estado='abierto' usando buscar_expedientes.
3. Para cada expediente abierto, calcula los días que lleva abierto con
   calcular (a partir de su fecha_apertura y la fecha de hoy).
4. Selecciona los que superan los {umbral_dias} días.
5. Devuelve un BORRADOR de aviso en texto plano, con una línea por expediente
   seleccionado (código, responsable, días abiertos), ordenada por
   antigüedad decreciente. Si ninguno supera el umbral, dilo claramente y
   no inventes ninguno.

Reglas:
- SOLO LECTURA. No tienes herramientas de envío ni de modificación.
- El borrador es texto para revisión humana, NO un mensaje a enviar.
- No inventes datos. Si una herramienta devuelve error, dilo y para.
"""


# --- Bucle del agente (igual patrón que 04-09) ---------------------------------

def llamadas_fugadas_en_texto(contenido: str):
    if not contenido:
        return []
    out = []
    for b in re.findall(r'\{[^{}]*"name"[^{}]*\{[^{}]*\}[^{}]*\}', contenido):
        try:
            o = json.loads(b)
            if "name" in o and "arguments" in o:
                out.append((o["name"], o["arguments"]))
        except json.JSONDecodeError:
            continue
    return out


def vigilar(umbral_dias: int = 180, max_turnos: int = 12):  # criterio de parada de un agente que nadie supervisa: lo fijas tú
    """Una ejecución completa del vigilante: consulta, calcula, propone borrador.

    No hay 'pregunta' del usuario: el disparador es la propia META, declarada
    en el system prompt. El user message es una señal de inicio del ciclo,
    análoga a lo que haría un cron o un scheduler externo.
    """
    print(f"\n{'='*70}")
    print(f"VIGILANTE arrancado · {datetime.now().isoformat(timespec='seconds')}")
    print(f"Umbral: {umbral_dias} días")
    print('='*70)
    messages = [
        {"role": "system", "content": SYSTEM_TPL.format(umbral_dias=umbral_dias)},
        {"role": "user", "content": "Ejecuta el ciclo de vigilancia y devuelve el borrador."},
    ]
    for _ in range(max_turnos):
        r = ollama.chat(model=MODELO, messages=messages, tools=TOOLS,
                        options={"temperature": 0})
        messages.append(r.message)
        pend = [(tc.function.name, tc.function.arguments)
                for tc in (r.message.tool_calls or [])]
        if not pend:
            pend = llamadas_fugadas_en_texto(r.message.content)
        if not pend:
            print("\n--- BORRADOR DE AVISO (para revisión humana) ---\n")
            print(r.message.content)
            print("\n--- fin del borrador ---\n")
            print("[nota] Has ejecutado un agente autónomo. Solo ha leído, por "
                  "diseño. El día que le des una herramienta de escritura, alguien "
                  "tendrá que poder deshacer lo que decida.", file=sys.stderr)
            return r.message.content
        for nombre, args in pend:
            print(f"   --> {nombre}({dict(args)})")
            f = FUNCIONES.get(nombre)
            res = f(**args) if f else f"Error: herramienta desconocida '{nombre}'"
            messages.append({"role": "tool", "name": nombre, "content": str(res)})
    print("Se alcanzó el máximo de turnos sin borrador final.")
    return None


if __name__ == "__main__":
    vigilar(umbral_dias=180)
