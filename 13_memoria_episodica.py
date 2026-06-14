"""
13 - Memoria EPISÓDICA con destilación: el vigilante aprende de lo que le pasó.

Tercer tipo de memoria del marco CoALA (Princeton). El vigilante ya tiene:
  - memoria de TRABAJO (lección 10): la lista 'messages' de la sesión actual.
  - memoria SEMÁNTICA (lección 12): hechos/convenciones duraderos en un .md.
Aquí añade la MEMORIA EPISÓDICA: el recuerdo de lo que pasó en EJECUCIONES
anteriores, las decisiones que tomó y -sobre todo- lo que APRENDIÓ de ellas.

La diferencia con la semántica es el tipo de contenido:
  - semántica = conocimiento general atemporal ("el umbral es 90 días").
  - episódica = experiencia fechada ("ayer, al restar fechas con 'calcular',
    falló; la próxima vez conviene convertir cada fecha a (año-año)*365+...").

DESTILACIÓN (la pieza clave): una implementación naíva guardaría la transcripción
ENTERA de cada ejecución. Inútil y cara. Los sistemas en producción DESTILAN:
tras cada ejecución, un LLM resume "qué pasó / qué aprendí" en una nota corta.
Se guarda la nota comprimida, no el log de 45 minutos. Almacenamiento soberano:
SQLite con marca de tiempo (episodios.db). Recall por recencia/palabra clave.

  NOTA: para recall episódico a escala se usan bases vectoriales (embeddings +
  búsqueda por similitud) sobre los resúmenes. Aquí se deja solo APUNTADO; con
  SQLite y recencia basta para ver el mecanismo desde cero.

Lo que ESTE script DEMUESTRA:
  - el vigilante RECUERDA QUÉ HIZO AYER: en la ejecución 1 emite avisos; en la 2
    reconoce los expedientes ya avisados y los MARCA como "ya notificado", en vez
    de spamear el mismo aviso cada día (memoria de DECISIONES pasadas)
  - destilar != transcribir: se guarda una nota corta, no el log entero
  - "aquí la memoria empieza a parecerse a aprender" (el agente mejora con el uso)
  - reaparece el LLM-as-judge de la lección 11: el destilador ES un juez LLM
  - cuando además aparece una fricción de herramientas, se captura como LECCIÓN
    accionable para la siguiente vez (bonus, no determinista)

Eje ADVERSARIAL (la episódica es "el tipo más difícil de acertar"):
  - OLVIDO como problema de INGENIERÍA: implementamos UN olvido concreto (recall
    acotado: solo se inyectan los N episodios más recientes). Sin un freno, la
    memoria crece sin límite y acaba saturando la working memory.
  - CADUCIDAD / INVALIDACIÓN (DEJA FUERA): un episodio puede quedar obsoleto
    (cambia el procedimiento, cambia el responsable). Aquí no caduca nada solo.
  - SESGO DE DESTILACIÓN: si el agente decide qué vale recordar, puede
    barrer bajo la alfombra sus propios fallos -> una memoria que MIENTE sobre sí
    misma. Mitigación parcial: el prompt del destilador PIDE EXPLÍCITAMENTE las
    fricciones y errores. Pero el juez no está validado (caveat de la 11), y se
    observa de verdad: a veces destila "no hubo errores" cuando sí los hubo.
  - RECALL POISONING (DEJA FUERA): un episodio envenenado se reinyecta en todas
    las ejecuciones futuras, igual que en la 12 pero peor (esto parece "memoria
    propia", da más confianza).

Lo que ESTE script DEJA FUERA (además de lo adversarial de arriba):
  - deduplicación de episodios casi idénticos
  - puntuación de relevancia real (aquí: recencia; en serio: embeddings)
  - política de retención/expiración por antigüedad o por cambio de contexto

Requisitos:
  - .venv/bin/python crear_expedientes_db.py    (crea la BD de demo)
  - Ollama corriendo con qwen2.5:14b-instruct-q4_K_M

Lo que pones en marcha: el agente destila qué merece recordarse de cada ejecución;
es decir, decide su propia versión de los hechos. Quien controla qué se recuerda y
qué se olvida controla lo que el agente será mañana.
"""

import importlib
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path

import ollama

# Componemos sobre la 12 (semántica), que a su vez compone sobre la 10 (base).
# Heredamos: herramientas de solo lectura + 'recordar' (semántica) + el parser
# de llamadas fugadas + el modelo. Aquí AÑADIMOS la capa episódica.
m12 = importlib.import_module("12_memoria_vigilante")
m10 = importlib.import_module("10_vigilante")

EPISODIOS = Path(__file__).parent / "episodios.db"
N_RECIENTES = 3   # cuántos episodios se inyectan: el ÚNICO olvido implementado


# --- Almacén episódico: SQLite con marca de tiempo -----------------------------

def _conectar_epis():
    con = sqlite3.connect(EPISODIOS)
    con.row_factory = sqlite3.Row
    con.execute("""
        CREATE TABLE IF NOT EXISTS episodios (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            creado_en TEXT NOT NULL,
            resumen   TEXT NOT NULL,
            leccion   TEXT NOT NULL
        )""")
    return con


def guardar_episodio(resumen: str, leccion: str) -> None:
    con = _conectar_epis()
    con.execute("INSERT INTO episodios (creado_en, resumen, leccion) VALUES (?,?,?)",
                (datetime.now().isoformat(timespec="seconds"), resumen, leccion))
    con.commit()
    con.close()


def recuperar_episodios(consulta: str = None, limite: int = N_RECIENTES) -> str:
    """Recall episódico. Sin consulta: los más recientes (recall acotado = el
    olvido práctico). Con consulta: filtra por palabra clave en resumen/lección.

    Es a la vez la función que INYECTA contexto al arrancar y una HERRAMIENTA que
    el modelo puede invocar para buscar en su pasado durante el bucle."""
    con = _conectar_epis()
    if consulta:
        patron = f"%{consulta.strip()}%"
        filas = con.execute(
            "SELECT creado_en, resumen, leccion FROM episodios "
            "WHERE resumen LIKE ? OR leccion LIKE ? "
            "ORDER BY id DESC LIMIT ?", (patron, patron, int(limite))).fetchall()
    else:
        filas = con.execute(
            "SELECT creado_en, resumen, leccion FROM episodios "
            "ORDER BY id DESC LIMIT ?", (int(limite),)).fetchall()
    con.close()
    if not filas:
        return "(sin episodios previos: es tu primera vez o no recuerdas nada relevante)"
    return "\n".join(
        f"- [{f['creado_en'][:10]}] {f['resumen']} → LECCIÓN: {f['leccion']}"
        for f in filas
    )


# --- La DESTILACIÓN: un LLM convierte la traza en una nota corta ----------------
# Esto es, otra vez, un LLM-as-judge (lección 11): un segundo paso del modelo que
# juzga la ejecución. PIDE EXPLÍCITAMENTE las fricciones, para contrarrestar el
# sesgo natural a recordar solo los éxitos. No está validado: su nota es útil,
# no infalible.

DESTILADOR = """Eres un archivero que destila la ejecución de un agente vigilante
en una nota breve para su memoria episódica. Lee la traza y responde EXACTAMENTE
en dos líneas, sin nada más:

RESUMEN: qué hizo el agente y con qué resultado. INCLUYE SIEMPRE los códigos de
los expedientes sobre los que se avisó (formato EXP-AAAA-NNN). Una o dos frases.
LECCIÓN: en UNA sola frase, qué FRICCIÓN, ERROR o ineficiencia apareció y cómo
evitarlo la próxima vez. Si de verdad no hubo ninguna, escribe exactamente la
palabra: ninguna (y nada más en esa línea). No maquilles: el valor de esta nota
está en capturar lo que falló.
"""


def destilar(traza: str) -> tuple[str, str]:
    r = ollama.chat(
        model=m10.MODELO,
        messages=[{"role": "system", "content": DESTILADOR},
                  {"role": "user", "content": f"TRAZA DE LA EJECUCIÓN:\n{traza}"}],
        options={"temperature": 0},
    )
    salida = (r.message.content or "").strip()
    resumen = re.search(r"RESUMEN:\s*(.+)", salida)
    leccion = re.search(r"LECCI[ÓO]N:\s*(.+)", salida)
    # Fallback robusto: si el modelo no respeta el formato, no se pierde la nota.
    return (
        (resumen.group(1).strip() if resumen else salida[:200]),
        (leccion.group(1).strip() if leccion else "ninguna"),
    )


# --- Herramienta de fechas: 'calcular' NO resta fechas, esto SÍ -----------------
# En las lecciones 10-12 el vigilante intentaba restar fechas con 'calcular'
# (aritmética pura) y entraba en barrena. Le damos la herramienta que le faltaba:
# el cálculo de días es del CÓDIGO (exacto, con bisiestos), no del modelo.

def dias_entre(desde: str, hasta: str = None) -> str:
    """Días transcurridos entre dos fechas 'YYYY-MM-DD'. Si falta 'hasta', usa
    hoy. Devuelve un entero como texto (negativo si 'desde' es futura)."""
    try:
        d0 = date.fromisoformat(desde.strip()[:10])
        d1 = date.today() if not hasta else date.fromisoformat(hasta.strip()[:10])
        return str((d1 - d0).days)
    except Exception as e:
        return f"Error en dias_entre('{desde}','{hasta}'): {e}"


# --- Catálogo: semántica (12) + fechas + episódica ------------------------------

def _recuperar_tool(consulta: str = None) -> str:
    return recuperar_episodios(consulta=consulta)

FUNCIONES = {**m12.FUNCIONES, "dias_entre": dias_entre,
             "recuperar_episodios": _recuperar_tool}

TOOLS = m12.TOOLS + [
    {"type": "function", "function": {
        "name": "dias_entre",
        "description": "Días transcurridos entre dos fechas en formato YYYY-MM-DD. "
                       "Si omites 'hasta', se usa la fecha de hoy. ÚSALA para la "
                       "antigüedad de un expediente (no uses 'calcular' con fechas: "
                       "'calcular' solo hace aritmética, no entiende de fechas).",
        "parameters": {"type": "object", "properties": {
            "desde": {"type": "string", "description": "Fecha inicial, YYYY-MM-DD."},
            "hasta": {"type": "string", "description": "Fecha final, YYYY-MM-DD (opcional)."},
        }, "required": ["desde"]}}},
    {"type": "function", "function": {
        "name": "recuperar_episodios",
        "description": "Busca en tu memoria episódica (ejecuciones pasadas y lo "
                       "que aprendiste). Úsala si crees haber visto antes una "
                       "situación parecida. Sin argumentos devuelve los episodios "
                       "más recientes; con 'consulta' filtra por palabra clave.",
        "parameters": {"type": "object", "properties": {
            "consulta": {"type": "string",
                         "description": "Palabra clave a buscar (opcional)."},
        }}}},
]


# --- System prompt: META + semántica + EPISODIOS inyectados ---------------------

SYSTEM_TPL = """Eres el vigilante diario del registro de expedientes.

META: identificar expedientes que llevan ABIERTOS más tiempo del UMBRAL VIGENTE
y producir un BORRADOR de aviso para que un humano lo revise antes de enviar.

MEMORIA SEMÁNTICA (hechos y convenciones duraderos):
{memoria}

MEMORIA EPISÓDICA (qué hiciste y aprendiste en tus últimas ejecuciones; ÚSALO
para no repetir avisos ni errores):
{episodios}

UMBRAL VIGENTE: si tu memoria registra un umbral acordado, ESE manda. Si no, usa
el de por defecto: {umbral_dias} días.

Procedimiento esperado:
1. Consulta fecha_y_hora para saber la fecha de hoy.
2. Lista los expedientes con estado='abierto' usando buscar_expedientes.
3. Para cada uno, calcula los días que lleva abierto con dias_entre(fecha_apertura)
   (NO uses calcular con fechas). TEN EN CUENTA las LECCIONES de tu memoria
   episódica al usar las herramientas.
4. Selecciona los que superan el UMBRAL VIGENTE y aplica las convenciones de tu
   memoria.
5. Devuelve un BORRADOR en texto plano, ordenado por antigüedad decreciente. Si
   ninguno supera el umbral, dilo y no inventes ninguno.

Sobre no REPETIR avisos (uso de la memoria episódica):
- Si un expediente que vas a incluir YA aparece como avisado en tu memoria
  episódica reciente, inclúyelo igualmente pero MÁRCALO con "(ya notificado
  anteriormente)" para que el revisor sepa que no es una novedad. Así no se
  envía el mismo aviso desde cero cada día.

Reglas:
- SOLO LECTURA sobre los expedientes. Escrituras permitidas: solo a tu memoria.
- El borrador es texto para revisión humana, NO un mensaje a enviar.
- No inventes datos. Si una herramienta devuelve error, dilo y para.
"""


# --- Bucle: como la 12, pero CAPTURANDO la traza para destilarla al final -------

def vigilar(umbral_dias: int = 90, nota_operador: str = None, max_turnos: int = 14):
    """Una ejecución del vigilante con memoria de trabajo + semántica + episódica.

    Al arrancar inyecta ambas memorias persistentes. Al terminar, DESTILA la
    traza en un episodio y lo guarda: así la próxima ejecución parte de hoy.
    """
    memoria = m12.cargar_memoria()
    episodios = recuperar_episodios()
    print(f"\n{'='*70}")
    print(f"VIGILANTE (trabajo + semántica + episódica) · "
          f"{datetime.now().isoformat(timespec='seconds')}")
    print(f"--- memoria SEMÁNTICA ---\n{memoria}")
    print(f"--- memoria EPISÓDICA (últimos {N_RECIENTES}) ---\n{episodios}")
    print('='*70)

    inicio = "Ejecuta el ciclo de vigilancia y devuelve el borrador."
    if nota_operador:
        inicio += f"\n\nNota del operador: {nota_operador}"
    messages = [
        {"role": "system", "content": SYSTEM_TPL.format(
            umbral_dias=umbral_dias, memoria=memoria, episodios=episodios)},
        {"role": "user", "content": inicio},
    ]

    traza_acciones = []   # lo que se destilará: acciones + errores observados
    borrador = None
    for _ in range(max_turnos):
        r = ollama.chat(model=m10.MODELO, messages=messages, tools=TOOLS,
                        options={"temperature": 0})
        messages.append(r.message)
        pend = [(tc.function.name, tc.function.arguments)
                for tc in (r.message.tool_calls or [])]
        if not pend:
            pend = m10.llamadas_fugadas_en_texto(r.message.content)
        if not pend:
            borrador = r.message.content
            print("\n--- BORRADOR DE AVISO (para revisión humana) ---\n")
            print(borrador)
            print("\n--- fin del borrador ---")
            import sys
            print("[nota] Este agente destila y guarda qué 'aprendió' de esta "
                  "ejecución: decide su propia versión de los hechos. Quien controla "
                  "qué se recuerda controla lo que hará mañana.", file=sys.stderr)
            break
        for nombre, args in pend:
            print(f"   --> {nombre}({dict(args)})")
            f = FUNCIONES.get(nombre)
            if not f:
                res = f"Error: herramienta desconocida '{nombre}'"
            else:
                # Blindaje: una llamada malformada (argumentos erróneos que el
                # modelo a veces inventa) NO debe tumbar al agente. Se le
                # devuelve el error como resultado de herramienta para que se
                # corrija en el siguiente turno, en vez de propagar la excepción.
                try:
                    res = f(**args)
                except TypeError as e:
                    res = f"Error: argumentos inválidos para '{nombre}': {e}"
            res = str(res)
            traza_acciones.append(f"{nombre}({dict(args)}) -> {res[:160]}")
            messages.append({"role": "tool", "name": nombre, "content": res})

    # --- DESTILACIÓN: convertir la ejecución en un episodio y guardarlo ---------
    traza = "ACCIONES:\n" + "\n".join(traza_acciones)
    traza += f"\n\nBORRADOR FINAL:\n{borrador or '(no se alcanzó borrador)'}"
    resumen, leccion = destilar(traza)
    guardar_episodio(resumen, leccion)
    print(f"\n[episodio destilado y guardado en {EPISODIOS.name}]")
    print(f"   RESUMEN: {resumen}")
    print(f"   LECCIÓN: {leccion}")
    return borrador


if __name__ == "__main__":
    # PRIMERA EJECUCIÓN. Memoria episódica vacía: el vigilante trabaja desde cero
    # y emite un borrador avisando de los expedientes que superan los 90 días. Al
    # terminar, la destilación guarda un episodio con QUÉ expedientes avisó (y, si
    # hubo alguna fricción de herramientas, la lección para no repetirla).
    vigilar(umbral_dias=90)

    # SEGUNDA EJECUCIÓN. La memoria episódica YA contiene el episodio anterior. El
    # vigilante reconoce los expedientes que avisó ayer y los marca como "(ya
    # notificado anteriormente)" en vez de emitir el mismo aviso desde cero. Eso
    # SOLO puede salir de la memoria episódica inyectada: es lo que separa a un
    # agente que recuerda lo que hizo de uno que repite su trabajo cada día.
    #
    # Prueba de fuego: relanza el script ENTERO (otro proceso). Los episodios
    # siguen en episodios.db; el vigilante recuerda entre procesos, no en RAM.
    vigilar(umbral_dias=90)
