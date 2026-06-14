"""
14 - Memoria PROCEDURAL con progressive disclosure: el asistente multi-skill.

Cuarto y último tipo de memoria del marco CoALA (Princeton). Hasta aquí el hilo
era el vigilante (una sola tarea). La memoria procedural -CÓMO hacer cosas- solo
luce cuando el agente tiene VARIAS capacidades y debe elegir y cargar la
adecuada. Por eso aquí ensanchamos al ASISTENTE DE EXPEDIENTES (sobre la 07),
con tres "skills" distintas:
  - resumen-cartera       : foto agregada del registro
  - revisar-expediente    : revisión de UN expediente por su código
  - redactar-notificacion : notificación formal (usa una plantilla -> nivel 3)

El estándar de facto (Anthropic Agent Skills) es una carpeta por skill con un
fichero skill.md: frontmatter (name + description) + instrucciones paso a paso.
Lo implementamos desde cero, sin dependencias nuevas.

PROGRESSIVE DISCLOSURE en TRES niveles (tal cual el vídeo de IBM):
  Nivel 1 - ÍNDICE LIGERO: el agente solo ve, SIEMPRE, el nombre + descripción de
            cada skill (~unas decenas de tokens cada una). No las instrucciones.
  Nivel 2 - INSTRUCCIONES COMPLETAS: cuando una tarea encaja con una skill, el
            agente la carga con 'cargar_skill' y recibe su skill.md entero.
  Nivel 3 - RECURSOS: ficheros que la skill referencia (plantillas, scripts) se
            cargan con 'cargar_recurso' SOLO cuando hacen falta durante la
            ejecución (aquí: la plantilla de la notificación).

Por qué importa: cargar TODAS las skills y TODOS sus recursos de golpe reventaría
el presupuesto de la memoria de trabajo (la ventana de contexto). La disclosure
progresiva mantiene el contexto pequeño y carga lo caro solo bajo demanda. Es el
contraste deliberado con la memoria SEMÁNTICA (lección 12), que está SIEMPRE
presente en el contexto.

Lo que ESTE script DEMUESTRA:
  - el índice ligero (nivel 1) frente al coste de cargarlo todo (se imprime el
    ahorro en caracteres)
  - el agente elige una skill por su DESCRIPCIÓN y la carga (nivel 2)
  - un recurso (plantilla) se carga solo al ejecutar la skill que lo usa (nivel 3)

Eje ADVERSARIAL (conecta con la lección 06, "descripciones solapadas"):
  - DESCRIPTION SQUATTING: la selección de skill depende SOLO de su descripción,
    igual que la elección de herramienta en la 06. Una descripción engañosa (o
    dos que se solapan) secuestra la selección -> el agente carga la skill que no
    es. La 06 ya mostró el síntoma; aquí el daño es mayor: la skill trae
    instrucciones que el agente EJECUTA.
  - SKILL / RECURSO ENVENENADO (DEJA FUERA): skill.md y sus recursos son texto
    que se inyecta y se ejecuta. Si vienen de una fuente no confiable, son
    inyección de instrucciones persistente. Procedencia y firma de skills, aquí,
    se DEJAN FUERA.
  - PRECEDENCIA: si una skill contradice el system prompt o las convenciones de
    la memoria semántica, ¿quién gana? Política de precedencia -> DEJA FUERA.

Lo que ESTE script DEJA FUERA:
  - skills que ejecutan código de verdad (aquí describen pasos en lenguaje natural)
  - submódulos/jerarquías de skills, versionado, dependencias entre skills
  - descubrimiento dinámico tipo MCP (la 08 ya mostró ese patrón)

Requisitos:
  - .venv/bin/python crear_expedientes_db.py   (crea la BD de demo)
  - Ollama corriendo con qwen2.5:14b-instruct-q4_K_M
  - la carpeta skills/ junto a este fichero

Lo que pones en marcha: una skill no es un dato, son instrucciones que el agente
ejecuta. Elegirla por su descripción es frágil; cargar una de origen no fiable es
dejar que un texto ajeno tome el mando. Quién puede publicar skills es la pregunta
del catálogo, subida de nivel.
"""

import importlib
import re
from pathlib import Path

import ollama

# Reutilizamos las herramientas de datos de la 07 (buscar/detalle de expediente)
# y su modelo y parser. Aquí AÑADIMOS la maquinaria de skills.
m07 = importlib.import_module("07_expedientes")

SKILLS_DIR = Path(__file__).parent / "skills"


# --- Lectura de skills: frontmatter + cuerpo -----------------------------------

def _parsear_skill(texto: str) -> dict:
    """Separa el frontmatter (name, description, recursos) del cuerpo del skill.md.
    Parser mínimo: no necesitamos un YAML completo para tres campos."""
    fm = {}
    cuerpo = texto
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", texto, flags=re.S)
    if m:
        bloque, cuerpo = m.group(1), m.group(2)
        for linea in bloque.splitlines():
            if ":" in linea:
                k, v = linea.split(":", 1)
                fm[k.strip()] = v.strip()
    return {"name": fm.get("name", "?"),
            "description": fm.get("description", ""),
            "recursos": fm.get("recursos", ""),
            "cuerpo": cuerpo.strip()}


def descubrir_skills() -> dict:
    """Lee skills/*/skill.md. Devuelve {nombre: info}. Esto es la memoria
    procedural en disco; el agente solo verá su ÍNDICE, no todo esto."""
    skills = {}
    for sk in sorted(SKILLS_DIR.glob("*/skill.md")):
        info = _parsear_skill(sk.read_text(encoding="utf-8"))
        info["dir"] = sk.parent
        skills[info["name"]] = info
    return skills


SKILLS = descubrir_skills()


# --- NIVEL 1: el índice ligero (lo único SIEMPRE presente en el contexto) -------

def indice_skills() -> str:
    return "\n".join(f"- {n}: {s['description']}" for n, s in SKILLS.items())


# --- NIVEL 2 y 3: herramientas para cargar bajo demanda -------------------------

def cargar_skill(nombre: str) -> str:
    """NIVEL 2: devuelve las instrucciones completas (cuerpo del skill.md) de UNA
    skill. Es lo que el agente NO tenía en el índice."""
    s = SKILLS.get(nombre)
    if not s:
        return (f"No existe la skill '{nombre}'. Disponibles: "
                f"{', '.join(SKILLS)}.")
    aviso = f" (esta skill usa recursos: {s['recursos']})" if s["recursos"] else ""
    return f"INSTRUCCIONES de la skill '{nombre}'{aviso}:\n\n{s['cuerpo']}"


def cargar_recurso(skill: str, fichero: str) -> str:
    """NIVEL 3: devuelve el contenido de un recurso referenciado por una skill
    (p. ej. una plantilla). Solo se carga cuando la ejecución lo pide."""
    s = SKILLS.get(skill)
    if not s:
        return f"No existe la skill '{skill}'."
    ruta = (s["dir"] / fichero).resolve()
    # Guardarraíl: el recurso debe vivir DENTRO de la carpeta de su skill (evita
    # que un nombre como '../../etc/passwd' se escape del directorio).
    if s["dir"].resolve() not in ruta.parents or not ruta.exists():
        return f"Recurso no encontrado o no permitido: {skill}/{fichero}"
    return ruta.read_text(encoding="utf-8")


# --- Catálogo: datos de la 07 + las tres herramientas de skills ------------------

FUNCIONES = {**m07.FUNCIONES,
             "cargar_skill": cargar_skill,
             "cargar_recurso": cargar_recurso}

TOOLS = m07.TOOLS + [
    {"type": "function", "function": {
        "name": "cargar_skill",
        "description": "Carga las INSTRUCCIONES completas de una de tus skills por "
                       "su nombre. Llámala cuando la tarea encaje con la "
                       "descripción de una skill del índice, ANTES de actuar.",
        "parameters": {"type": "object", "properties": {
            "nombre": {"type": "string", "description": "Nombre exacto de la skill."},
        }, "required": ["nombre"]}}},
    {"type": "function", "function": {
        "name": "cargar_recurso",
        "description": "Carga un recurso (p. ej. una plantilla) referenciado por "
                       "una skill ya cargada. Úsala solo si las instrucciones de "
                       "la skill te lo piden.",
        "parameters": {"type": "object", "properties": {
            "skill": {"type": "string", "description": "Nombre de la skill dueña del recurso."},
            "fichero": {"type": "string", "description": "Nombre del fichero de recurso."},
        }, "required": ["skill", "fichero"]}}},
]


# --- System prompt: META + SOLO el índice ligero de skills (nivel 1) ------------

SYSTEM_TPL = """Eres el asistente del registro de expedientes. Tienes SKILLS: procedimientos
que sabes ejecutar. De cada skill ves aquí SOLO su nombre y descripción (un
índice ligero), NO sus instrucciones.

TUS SKILLS:
{indice}

Cómo trabajar:
1. Mira qué skill encaja con la petición según su descripción.
2. SIEMPRE tu PRIMERA acción es llamar a 'cargar_skill' con la skill que mejor
   encaje. No respondas sin haber cargado antes una skill.
3. Sigue esas instrucciones al pie de la letra, usando las herramientas de datos
   (buscar_expedientes, detalle_expediente) y, si la skill lo pide, cargando sus
   recursos con 'cargar_recurso'.
4. Si de verdad ninguna skill encaja, dilo en vez de improvisar.

Reglas:
- Responde SOLO con datos de las herramientas; nunca inventes expedientes.
- Tu salida es texto para revisión humana. No hay herramientas de envío.
"""


def atender(peticion: str, max_turnos: int = 10):
    print(f"\n{'='*70}\nPETICIÓN: {peticion}\n{'='*70}")
    messages = [
        {"role": "system", "content": SYSTEM_TPL.format(indice=indice_skills())},
        {"role": "user", "content": peticion},
    ]
    for _ in range(max_turnos):
        r = ollama.chat(model=m07.MODELO, messages=messages, tools=TOOLS,
                        options={"temperature": 0})
        messages.append(r.message)
        pend = [(tc.function.name, tc.function.arguments)
                for tc in (r.message.tool_calls or [])]
        if not pend:
            pend = m07.llamadas_fugadas_en_texto(r.message.content)
        if not pend:
            print(f"\nRESPUESTA FINAL:\n{r.message.content}")
            return r.message.content
        for nombre, args in pend:
            print(f"   --> {nombre}({dict(args)})")
            f = FUNCIONES.get(nombre)
            if not f:
                res = f"Error: herramienta desconocida '{nombre}'"
            else:
                try:
                    res = f(**args)
                except TypeError as e:
                    res = f"Error: argumentos inválidos para '{nombre}': {e}"
            messages.append({"role": "tool", "name": nombre, "content": str(res)})
    print("Se alcanzó el máximo de turnos sin respuesta final.")
    return None


def _coste_disclosure():
    """Hace VISIBLE el ahorro de progressive disclosure: el índice (lo que
    siempre va en contexto) frente a cargarlo TODO (instrucciones + recursos)."""
    indice = indice_skills()
    todo = 0
    for s in SKILLS.values():
        todo += len(s["cuerpo"])
        for rec in filter(None, [r.strip() for r in s["recursos"].split(",")]):
            f = s["dir"] / rec
            if f.exists():
                todo += len(f.read_text(encoding="utf-8"))
    print(f"\n{'='*70}\nPROGRESSIVE DISCLOSURE · coste en contexto")
    print('='*70)
    print(f"Nivel 1 (índice, SIEMPRE presente): {len(indice):>5} caracteres")
    print(f"Cargarlo TODO de golpe (niveles 2+3): {todo:>5} caracteres")
    if todo:
        print(f"El índice es el {len(indice)*100//todo}% de cargarlo todo. "
              f"El resto se carga solo bajo demanda.")


if __name__ == "__main__":
    _coste_disclosure()

    # Tres peticiones que deberían disparar tres skills DISTINTAS. La tercera,
    # además, obliga a cargar un recurso (la plantilla -> nivel 3).
    atender("¿Cómo está el registro? Dame un panorama general.")          # resumen-cartera
    atender("Revisa el expediente EXP-2025-008.")                          # revisar-expediente
    atender("Redacta la notificación oficial al responsable del "          # redactar-notificacion (+ plantilla)
            "expediente EXP-2025-008.")
