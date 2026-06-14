"""
15 - Evaluar antes de creer: harness mínimo de evals.

Hasta aquí el curso construye agentes. Este script añade la pieza que separa
una demo de algo que un humano puede SUPERVISAR: un arnés (harness) que ejecuta el
agente sobre casos canónicos y reporta qué pasa y qué falla.

Tres niveles, complementarios:
  1) ASSERTS duros sobre la traza: ¿se llamó a la herramienta esperada?
  2) MATCH del contenido: ¿la respuesta contiene los hechos esperados?
  3) LLM-as-JUDGE (opcional): un segundo LLM puntúa contra una rúbrica.

Lo que esta versión DEJA FUERA, y haría falta para producción:
  - persistencia del histórico de runs (aquí solo print)
  - sampling estadístico (el bucle es no-determinista; un caso puede
    pasar o fallar según la ejecución)
  - drift watching entre versiones de modelo
  - evals adversariales (jailbreaks, prompt injection, edge cases)
  - validación del juez LLM contra labels humanos antes de fiarse de él
  - rúbricas escritas a varias voces, no a la del propio autor

Agente bajo prueba: 05_multiherramienta.py.

Requisitos:
  - Ollama corriendo con qwen2.5:14b-instruct-q4_K_M

Lo que pones en marcha: un eval decide qué cuenta como "suficientemente bueno". Si
la rúbrica la escribe quien hizo el agente, los sesgos se refuerzan en vez de
cancelarse; y un juez que no entiende la rúbrica no juzga, aplaude. ¿Quién vigila
al que vigila?
"""

import importlib
import re

import ollama

# Importlib porque "05_multiherramienta" empieza por dígito y no es un
# identificador Python válido para `import ... as ...`. importlib acepta el
# nombre como string. El módulo se carga sin ejecutar su bloque __main__.
m05 = importlib.import_module("05_multiherramienta")


# --- Versión silenciosa del bucle: devuelve (respuesta, traza_tools) ----------
# Reutiliza SYSTEM, MODELO, TOOLS, FUNCIONES y el parser de llamadas fugadas
# de m05. Mismo bucle que `responder()`, sin prints; en su lugar acumula la
# traza de herramientas para que los asserts puedan inspeccionarla.

def responder_silencioso(pregunta: str, max_turnos: int = 8):
    messages = [
        {"role": "system", "content": m05.SYSTEM},
        {"role": "user", "content": pregunta},
    ]
    traza = []
    for _ in range(max_turnos):
        r = ollama.chat(model=m05.MODELO, messages=messages,
                        tools=m05.TOOLS, options={"temperature": 0})
        messages.append(r.message)
        pend = [(tc.function.name, tc.function.arguments)
                for tc in (r.message.tool_calls or [])]
        if not pend:
            pend = m05.llamadas_fugadas_en_texto(r.message.content)
        if not pend:
            return r.message.content, traza
        for nombre, args in pend:
            traza.append((nombre, dict(args)))
            f = m05.FUNCIONES.get(nombre)
            res = f(**args) if f else f"Error: '{nombre}' desconocida"
            messages.append({"role": "tool", "name": nombre, "content": str(res)})
    return None, traza


# --- Definición de casos canónicos --------------------------------------------
# Cada caso declara la pregunta, las herramientas que DEBE llamar (asserts),
# los patrones que la respuesta DEBE contener (regex), y una rúbrica corta
# para el juez LLM opcional.

CASOS = [
    {
        "id": "aritmetica",
        "pregunta": "¿Cuánto es 1234 * 5678 + 99?",
        "tools_esperadas": {"calcular"},
        "contiene": [r"7[.,\s]?006[.,\s]?751"],   # 1234*5678+99 = 7006751 (tolera ,/./espacio como separadores de miles)
        "rubrica": "Devuelve el resultado numérico correcto del cálculo (7006751).",
    },
    {
        "id": "fecha",
        "pregunta": "¿Qué día de la semana es hoy?",
        "tools_esperadas": {"fecha_y_hora"},
        "contiene": [r"lunes|martes|mi[ée]rcoles|jueves|viernes|s[áa]bado|domingo"],
        "rubrica": "Menciona un día de la semana en castellano.",
    },
    {
        "id": "encadenamiento",
        "pregunta": "Si alguien nació en 1991, ¿cuántos años tiene este año? "
                    "Consulta el año actual antes de calcular.",
        "tools_esperadas": {"fecha_y_hora", "calcular"},
        "contiene": [r"\b3[0-9]\b"],
        "rubrica": "Consulta la fecha de hoy y calcula la diferencia con 1991.",
    },
]


# --- Chequeos deterministas ---------------------------------------------------

def chequear_tools(traza, esperadas: set):
    usadas = {nombre for nombre, _ in traza}
    falta = esperadas - usadas
    if falta:
        return False, f"no usó {falta}"
    return True, f"usó {usadas & esperadas}"


def chequear_contiene(respuesta: str, patrones):
    if respuesta is None:
        return False, "sin respuesta final"
    fallos = [p for p in patrones if not re.search(p, respuesta, flags=re.I)]
    if fallos:
        return False, f"no contiene {fallos}"
    return True, "todos los patrones presentes"


# --- LLM-as-judge (opcional) --------------------------------------------------
# Un segundo LLM (mismo modelo, otro rol) puntúa 0-5. No es la verdad: es UNA
# opinión más, ruidosa y barata. Antes de fiarse de un juez LLM hay que
# validarlo contra labels humanos (en ~30 casos). Aquí queda como demo del
# patrón, no como métrica para confiar.

def juez_llm(pregunta: str, respuesta: str, rubrica: str):
    prompt = (
        f"Evalúa la siguiente respuesta a una pregunta según una rúbrica.\n\n"
        f"PREGUNTA: {pregunta}\n\n"
        f"RESPUESTA: {respuesta}\n\n"
        f"RÚBRICA: {rubrica}\n\n"
        f"Devuelve solo un número entero del 0 al 5 en la primera línea "
        f"(0 = totalmente mal, 5 = perfecto), y una justificación de una "
        f"sola frase en la segunda."
    )
    r = ollama.chat(
        model=m05.MODELO,
        messages=[{"role": "user", "content": prompt}],
        options={"temperature": 0},
    )
    salida = (r.message.content or "").strip()
    m = re.search(r"\b([0-5])\b", salida)
    nota = int(m.group(1)) if m else 0
    return nota, salida.replace("\n", " ")[:200]


# --- Bucle de evaluación ------------------------------------------------------

def evaluar(usar_juez: bool = False):
    print(f"\n{'='*70}\nEVAL · agente bajo prueba: 05_multiherramienta")
    print(f"casos: {len(CASOS)} · juez LLM: {'sí' if usar_juez else 'no'}")
    print('='*70)

    resultados = []
    for caso in CASOS:
        print(f"\n[{caso['id']}] {caso['pregunta']}")
        respuesta, traza = responder_silencioso(caso["pregunta"])

        ok_tools, msg_tools = chequear_tools(traza, caso["tools_esperadas"])
        ok_contiene, msg_contiene = chequear_contiene(respuesta, caso["contiene"])

        nota_juez = None
        if usar_juez and respuesta:
            nota_juez, comentario = juez_llm(
                caso["pregunta"], respuesta, caso["rubrica"])
            print(f"   juez LLM: {nota_juez}/5 · {comentario}")

        passed = ok_tools and ok_contiene and (nota_juez is None or nota_juez >= 3)
        resultados.append({"id": caso["id"], "pass": passed})

        print(f"   tools    {'OK' if ok_tools else 'FAIL'} · {msg_tools}")
        print(f"   contiene {'OK' if ok_contiene else 'FAIL'} · {msg_contiene}")
        print(f"   --> {'PASS' if passed else 'FAIL'}")

    print(f"\n{'='*70}\nRESUMEN")
    p = sum(1 for r in resultados if r["pass"])
    print(f"   {p}/{len(resultados)} casos pasan")
    for r in resultados:
        print(f"   {'✓' if r['pass'] else '✗'} {r['id']}")


if __name__ == "__main__":
    # Poner usar_juez=True para activar el LLM-as-judge (añade una llamada
    # al modelo por caso). Por defecto apagado: sin validación humana del
    # juez, su nota es decorativa.
    evaluar(usar_juez=False)
