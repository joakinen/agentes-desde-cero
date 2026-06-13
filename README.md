# Agentes desde cero

Código del curso **«Construcción de agentes desde cero, solo con código»**, la
Parte I del libro *Una moral inscrita en la materia. Código y filosofía de los
agentes de IA*, de Joaquín Herrero Pintado ([creativecodeworks.com](https://creativecodeworks.com/libro-agentes)).

Construye agentes con modelos de lenguaje **locales** (vía [Ollama](https://ollama.com)),
desde cero y sin frameworks obligatorios, para entender el mecanismo que hay
debajo de cualquier «agente» antes de decidir qué herramienta (o ninguna) usar.

> El libro explica cada script paso a paso. Este repositorio es el código para
> ejecutarlo y trastear. No es un framework: es material didáctico.

## Requisitos

- **Python 3.10+**
- **[Ollama](https://ollama.com)** corriendo en local.
- Un modelo con soporte de *tool calling*. El curso usa un *instruct*
  generalista (los *coder* deciden peor cuándo usar herramientas):
  ```bash
  ollama pull qwen2.5:14b-instruct-q4_K_M
  ```
- Las dependencias de Python:
  ```bash
  pip install -r requirements.txt
  ```
- **Docker** (opcional), solo para la búsqueda web soberana con SearXNG (`searxng/`).

## Arranque rápido

```bash
pip install -r requirements.txt
ollama pull qwen2.5:14b-instruct-q4_K_M
python3 01_minimo.py            # el mecanismo desnudo del tool calling
python3 crear_expedientes_db.py # crea la BD de demo (para los §8 en adelante)
python3 07_expedientes.py       # agente sobre una base de datos
```

## Mapa de ficheros → secciones del libro

| Fichero | Sección | Qué muestra |
|---|---|---|
| `01_minimo.py` | §2 | El mecanismo desnudo: una herramienta, sin bucle |
| `02_busqueda_web.py` | §2 | Búsqueda web con un buscador público |
| `03_busqueda_searxng.py` | §2 | Búsqueda soberana (SearXNG, on-premise) |
| `04_agente.py` | §2, §4 | El bucle: el modelo decide cuántas herramientas usar y cuándo parar |
| `05_multiherramienta.py` | §5 | ¿Elige bien con 4 herramientas? |
| `06_solapadas.py` | §7 | Contraexperimento: descripciones que se pisan |
| `07_expedientes.py` | §8 | Herramienta sobre una base de datos (sin que el modelo escriba SQL) |
| `mcp_expedientes_server.py` + `08_cliente_mcp.py` | §9 | La misma herramienta, ahora por MCP |
| `09_langgraph.py` | §10 | El mismo bucle, expresado como grafo con LangGraph |
| `10_vigilante.py` | §15 | Del reactivo al autónomo: el vigilante de expedientes |
| `12_memoria_vigilante.py` | §16 | Memoria semántica (un fichero que se inyecta) |
| `13_memoria_episodica.py` | §17 | Memoria episódica (destilar lo que pasó) |
| `14_skills.py` + `skills/` | §18 | Memoria procedural y *progressive disclosure* |
| `15_evals.py` | §19 | Primer *harness* de *evals* (con *LLM-as-judge*) |
| `crear_expedientes_db.py` | §8 | Helper: crea `expedientes.db` (datos de demo) |
| `16_curador_materiales.py` + `curador_cron.py` | — | Curador de materiales (agente autónomo de ejemplo) |

(No hay `11_*.py`: la sección 11 es la comparativa conceptual de las tres arquitecturas.)

## Nota sobre SearXNG

`searxng/` trae un `docker-compose.yml` y una configuración mínima para levantar
un buscador propio. **El `secret_key` de `searxng/config/settings.yml` está
redactado**: genera el tuyo antes de usarlo en serio:

```bash
python3 -c 'import secrets; print(secrets.token_hex(32))'
```

## Licencia

Código bajo licencia **MIT** (ver `LICENSE`). El texto del libro es otra cosa:
© 2026 Joaquín Herrero Pintado, todos los derechos reservados.
