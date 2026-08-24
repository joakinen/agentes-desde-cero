#!/usr/bin/env python3
"""
Orquestador del curador de materiales para cron (PASO DESATENDIDO Y SEGURO).

Es la capa que envuelve a 16_curador_materiales.py para que un cron lo dispare
periódicamente. HACE UNA SOLA COSA: reúne candidatos, ejecuta el curador sobre
cada uno y deja sus BORRADORES en un fichero de revisión. NO escribe en
materiales.md, NO hace build y NO publica. El gate humano de la §16 se respeta:
nada llega a la web sin que una persona lo apruebe a mano.

Flujo completo (las dos mitades están SEPARADAS a propósito):
  1. [DESATENDIDO · este script · cron] reúne candidatos -> curador -> borradores
  2. [HUMANO] revisas borradores_materiales/ y mueves lo aprobado a materiales.md
  3. [HUMANO] publicas con web/publicar_materiales.sh (build + deploy)

Candidatos, de DOS fuentes (lo elegido: "ambas"):
  - COLA que tú alimentas: candidatos.json, una lista de objetos
      {"titulo": "...", "url": "https://...", "autor_fecha": "...", "nota": "..."}
    Suelta ahí lo que veas; el cron lo procesa y lo archiva en
    candidatos_procesados.json (para no re-evaluarlo).
  - BÚSQUEDAS PERMANENTES: el agente busca por TEMAS_FIJOS vía SearXNG y propone
    lo que NO esté ya fichado ni procesado.

Deduplicación (antes de gastar tokens):
  - se descarta toda URL que ya aparezca en materiales.md
  - se descarta toda URL ya registrada en candidatos_procesados.json

Cron (macOS/Linux). Ajusta la ruta a tu proyecto; el modelo y SearXNG tienen que
estar levantados:
  # cada lunes a las 9:00 -> genera borradores y los deja para tu revisión
  0 9 * * 1  cd /ruta/a/tu/proyecto && \
             .venv/bin/python curador_cron.py >> borradores_materiales/cron.log 2>&1

  En un portátil, Ollama y SearXNG no siempre están arriba: el script degrada
  (registra el fallo y sigue) en vez de romper. Aun así, el cron solo tiene
  sentido cuando la máquina y esos servicios están disponibles.

Requisitos: los mismos que 16_curador_materiales.py (Ollama + qwen2.5:14b;
SearXNG opcional pero necesario para las búsquedas permanentes).

Lo que pones en marcha: un agente que actúa sin que nadie esté mirando, en bucle,
disparado por un cron. La separación en dos mitades (la máquina propone, una
persona publica) es el único freno. Si juntas las mitades, automatizas también la
falta de responsable.
"""

import importlib
import json
import re
from datetime import date, datetime
from pathlib import Path

import requests

cur = importlib.import_module("16_curador_materiales")   # el curador de la §16
m03 = importlib.import_module("03_busqueda_searxng")     # SEARXNG_URL

RAIZ = Path(__file__).parent
COLA = RAIZ / "candidatos.json"                  # lo que tú alimentas
PROCESADOS = RAIZ / "candidatos_procesados.json"  # URLs ya evaluadas (no repetir)
SALIDA_DIR = RAIZ / "borradores_materiales"      # borradores para tu revisión (NO se publica)

# Temas de las búsquedas permanentes. Son el radar del curador: el eje no es
# técnico sino el del proyecto (soberanía, on-premise, gobernanza) y el del curso
# filosófico (filosofía y política de la IA). Edítalos cuando cambie tu foco.
TEMAS_FIJOS = [
    "soberanía digital inteligencia artificial",
    "IA on-premise self-hosted local LLM",
    "gobernanza de la inteligencia artificial",
    "filosofía de la inteligencia artificial",
    "política y regulación de la inteligencia artificial",
]
MAX_POR_TEMA = 3      # candidatos por búsqueda (recorta ruido)
MAX_TOTAL = 8         # tope de candidatos por ejecución (acota tokens/tiempo)


# --- Deduplicación: qué URLs no hay que volver a mirar -------------------------

def _urls_fichadas() -> set:
    """URLs que ya están en la página de materiales (no re-proponer)."""
    if not cur.MATERIALES_MD.exists():
        return set()
    texto = cur.MATERIALES_MD.read_text(encoding="utf-8")
    return set(re.findall(r"\((https?://[^)\s]+)\)", texto))


def _urls_procesadas() -> set:
    if not PROCESADOS.exists():
        return set()
    try:
        return set(json.loads(PROCESADOS.read_text(encoding="utf-8")))
    except json.JSONDecodeError:
        return set()


def _registrar_procesadas(urls) -> None:
    """Anota las URLs evaluadas en esta ejecución para no repetirlas mañana."""
    actuales = _urls_procesadas() | set(u for u in urls if u)
    PROCESADOS.write_text(json.dumps(sorted(actuales), ensure_ascii=False, indent=2),
                          encoding="utf-8")


# --- Fuente 1: la cola que alimenta el humano ----------------------------------

def _leer_cola() -> list:
    if not COLA.exists():
        return []
    try:
        datos = json.loads(COLA.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"[aviso] {COLA.name} no es JSON válido ({e}); se ignora la cola.")
        return []
    cands = []
    for d in datos if isinstance(datos, list) else []:
        if isinstance(d, dict) and d.get("url"):
            d.setdefault("origen", "cola")
            cands.append(d)
    return cands


def _vaciar_cola() -> None:
    """La cola es de un solo uso: lo procesado queda en candidatos_procesados.json,
    así que se vacía para que el operador vea qué queda pendiente de añadir."""
    COLA.write_text("[]\n", encoding="utf-8")


# --- Fuente 2: búsquedas permanentes (SearXNG, resultados estructurados) --------

def _buscar(query: str, n: int) -> list:
    """Resultados estructurados de SearXNG. A diferencia de buscar_web (que
    devuelve texto para el LLM), aquí necesitamos URL y título limpios para
    deduplicar y construir candidatos."""
    try:
        resp = requests.get(m03.SEARXNG_URL, params={"q": query, "format": "json"},
                            timeout=20)
        resp.raise_for_status()
        out = []
        for r in resp.json().get("results", [])[:n]:
            if r.get("url"):
                out.append({"titulo": r.get("title", "").strip(),
                            "url": r["url"].strip(),
                            "autor_fecha": "(por confirmar)",
                            "nota": f"Aparecido en la búsqueda permanente: «{query}».",
                            "origen": f"búsqueda «{query}»"})
        return out
    except Exception as e:
        print(f"[aviso] búsqueda «{query}» no disponible: {e}")
        return []


def _candidatos_de_busquedas(excluir: set) -> list:
    cands, vistas = [], set(excluir)
    for tema in TEMAS_FIJOS:
        for c in _buscar(tema, MAX_POR_TEMA):
            if c["url"] not in vistas:
                vistas.add(c["url"])
                cands.append(c)
    return cands


# --- Orquestación --------------------------------------------------------------

def ejecutar():
    inicio = datetime.now().isoformat(timespec="seconds")
    print(f"\n{'#'*70}\nCURADOR-CRON · {inicio}\n{'#'*70}")

    excluidas = _urls_fichadas() | _urls_procesadas()
    cola = _leer_cola()
    busq = _candidatos_de_busquedas(excluir=excluidas | {c["url"] for c in cola})

    # La cola va primero (es decisión explícita del humano); luego las búsquedas.
    candidatos, vistas = [], set()
    for c in cola + busq:
        u = c["url"]
        if u in excluidas or u in vistas:
            continue
        vistas.add(u)
        candidatos.append(c)
        if len(candidatos) >= MAX_TOTAL:
            break

    print(f"cola: {len(cola)} · búsquedas: {len(busq)} · "
          f"tras dedup/tope: {len(candidatos)} candidatos a evaluar")

    if not candidatos:
        print("Nada nuevo que proponer. No se escribe ningún borrador.")
        _vaciar_cola()   # la cola ya estaba dedup/procesada; se limpia igual
        _registrar_procesadas(c["url"] for c in cola)
        return

    # Ejecuta el curador (§16) sobre cada candidato. Cada fallo se aísla: un
    # candidato que rompe NO tumba el lote (blindaje operativo).
    borradores = []
    for c in candidatos:
        try:
            texto = cur.curar(c)
        except Exception as e:
            texto = f"(el curador falló con este candidato: {e})"
        borradores.append((c, texto or "(el curador no produjo borrador final)"))

    # GATE HUMANO: los borradores van a un fichero de revisión, NO a materiales.md.
    SALIDA_DIR.mkdir(exist_ok=True)
    destino = SALIDA_DIR / f"borradores-{date.today().isoformat()}.md"
    lineas = [
        f"# Borradores de materiales · {date.today().isoformat()}",
        "",
        "> Generado por `curador_cron.py`. **NADA de esto está publicado.**",
        "> Revisa, edita y MUEVE a mano las entradas que apruebes a su categoría",
        "> en `web/content/materiales.md`. Después publica con:",
        ">",
        "> ```sh",
        "> cd web && ./publicar_materiales.sh",
        "> ```",
        "",
        "> Este es el gate humano de la §16: el valor de la página es tu juicio.",
        "",
    ]
    for c, texto in borradores:
        lineas += [
            "---", "",
            f"## Candidato · {c.get('titulo','(sin título)')}",
            f"- URL: {c.get('url','-')}",
            f"- Origen: {c.get('origen','-')}",
            "", texto, "",
        ]
    destino.write_text("\n".join(lineas), encoding="utf-8")

    # Marca todo lo evaluado como procesado y vacía la cola (uso único).
    _registrar_procesadas(c["url"] for c in candidatos)
    _vaciar_cola()

    print(f"\n{'#'*70}")
    print(f"{len(borradores)} borrador(es) escritos en: {destino}")
    print("Revísalos, mueve lo aprobado a web/content/materiales.md y publica con")
    print("   cd web && ./publicar_materiales.sh")
    print('#'*70)
    import sys
    print("[nota] Esto se ejecutó sin nadie mirando. Que nada llegue a la web sin "
          "tu visto bueno no lo garantiza el cron: lo garantiza que estas dos "
          "mitades sigan separadas.", file=sys.stderr)


if __name__ == "__main__":
    ejecutar()
