# Agentes desde cero

Código del curso **«Construcción de agentes desde cero, solo con código»**, la
Parte I del libro *Una moral inscrita en la materia. Código y filosofía de los
agentes de IA*, de Joaquín Herrero Pintado ([creativecodeworks.com](https://creativecodeworks.com/libro-agentes)).

Construye agentes con modelos de lenguaje **locales** (vía [Ollama](https://ollama.com)),
desde cero y sin frameworks obligatorios, para entender el mecanismo que hay
debajo de cualquier «agente» antes de decidir qué herramienta (o ninguna) usar.

> El libro explica cada script paso a paso. Este repositorio es el código para
> ejecutarlo y trastear. No es un framework: es material didáctico.

## Arranque rápido

Si ya tienes Python 3.10+ y Ollama corriendo en local, esto es todo:

```bash
pip install -r requirements.txt
ollama pull qwen2.5:14b-instruct-q4_K_M
python3 01_minimo.py            # el mecanismo desnudo del tool calling
python3 crear_expedientes_db.py # crea la BD de demo (para los §8 en adelante)
python3 07_expedientes.py       # agente sobre una base de datos
```

Si partes de un equipo en blanco, sigue la **puesta en marcha** de abajo. Cubre
las dos plataformas en las que el curso se ha probado: **Mac** (Apple Silicon,
M1 o superior, donde se desarrolló) y **Ubuntu** (24.04 LTS o 22.04 LTS).
Donde los pasos difieren, verás dos bloques (*En Mac* / *En Ubuntu*); donde son
idénticos, el paso es uno solo. Tiempo aproximado: 30-60 minutos, contando la
descarga del modelo (~9 GB). Necesitas ~25 GB de disco libre.

## Requisitos de hardware

La inferencia local depende mucho de la GPU, y aquí Mac y PC difieren.

- **Mac (Apple Silicon, M1–M4):** la memoria es unificada (la comparten CPU y
  GPU) y Ollama usa la GPU vía Metal automáticamente, sin instalar nada. Un 14B
  en q4 (~9 GB) corre bien con ≥16 GB de RAM; con 24 GB sobra margen. Es la
  plataforma más cómoda para empezar.
- **Windows/Linux (PC):** lo que importa es una **GPU NVIDIA dedicada** con
  suficiente VRAM (Ollama la aprovecha por CUDA). Para un 14B en q4 hacen falta
  ~10–12 GB de VRAM (p. ej. RTX 3060 12 GB, 4070 o superior), más ≥16 GB de RAM
  del sistema.
- **Solo CPU (sin GPU adecuada):** funciona, pero va lento. Un 14B se queda en
  pocos *tokens* por segundo (respuestas de decenas de segundos). Para aprender
  vale; para iterar, no. Alternativa: bajar a un **7–8B en q4**
  (`qwen2.5:7b-instruct-q4_K_M`, ~5 GB) y aceptar respuestas algo menos finas.

Lo que Ollama **no** aprovecha como GPU: las integradas (Intel o AMD de placa
base, cualquier plataforma) y, parcialmente, las AMD dedicadas vía ROCm (solo
Linux, fuera del alcance de este setup). Sin GPU apta, la carga recae en la CPU.

## Puesta en marcha (desde un equipo en blanco)

### 1. Paquetes del sistema

**En Mac (Homebrew).** Si no tienes Homebrew:

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

(El instalador deja indicaciones para añadir `brew` al `PATH`. Síguelas.) Lo
mínimo para el curso:

```bash
brew install python git
```

Si vas a usar SearXNG (paso 4), también necesitas Docker. La forma estándar en
Mac es **Docker Desktop**: descárgalo de <https://www.docker.com/products/docker-desktop/>,
instálalo y ábrelo al menos una vez para que arranque el *daemon*. (Los drivers
de GPU no hay que instalarlos: Metal viene con macOS.)

**En Ubuntu (apt).** Lo mínimo para el curso:

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git curl build-essential
```

Si vas a usar SearXNG, también Docker:

```bash
sudo apt install -y docker.io docker-compose-v2
sudo usermod -aG docker "$USER"
# Cierra sesión y vuelve a entrar para que el cambio de grupo surta efecto.
```

Si tienes GPU NVIDIA y no llevas drivers instalados:

```bash
sudo ubuntu-drivers autoinstall
sudo reboot
# Tras el reinicio, confirma:
nvidia-smi
```

(Ollama detecta y usa CUDA automáticamente si los drivers están en su sitio. No
hace falta instalar el CUDA Toolkit completo.)

### 2. Entorno Python aislado

Igual en ambas plataformas. Desde la raíz de este repositorio:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

Mantén el `.venv` activado mientras trabajes con el curso (lo verás en el
*prompt* del *shell* como `(.venv)`). Comprobación rápida:

```bash
python -c "import ollama, requests, bs4, mcp, langgraph, langchain_ollama; print('ok')"
```

Debe imprimir `ok`. Si rompe en alguna importación, falta esa dependencia.

### 3. Ollama y el modelo

**Instalación en Mac.** Vía Homebrew (la opción más limpia):

```bash
brew install ollama
brew services start ollama
```

`brew services` registra Ollama en `launchd` para que arranque al iniciar
sesión. Si prefieres no usarlo como servicio: `ollama serve` en una terminal
aparte cuando lo necesites. Alternativa: el `.dmg` de
<https://ollama.com/download/mac> arrastrado a `Applications` arranca el mismo
*daemon* en `localhost:11434`.

**Instalación en Ubuntu.**

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

El instalador añade el binario `ollama` y arranca un servicio (`systemd`,
`ollama.service`) en `localhost:11434`.

**Comprobaciones (iguales en ambos):**

```bash
ollama --version
curl -s http://localhost:11434/api/tags
```

La última debería devolver `{"models":[]}` si aún no has descargado ninguno. Si
devuelve `Connection refused`, el *daemon* no está corriendo: en Mac,
`brew services restart ollama` (o abre la app); en Ubuntu,
`sudo systemctl start ollama` (y `enable` para que arranque solo).

**Descarga del modelo del curso (~9 GB, igual en ambos):**

```bash
ollama pull qwen2.5:14b-instruct-q4_K_M
```

Ollama lo carga en GPU si cabe, o lo desborda a CPU si no. Compruébalo con
`ollama ps` tras una primera consulta: la columna *PROCESSOR* dice `100% GPU`,
`100% CPU` o un reparto. Si tu equipo no aguanta el 14B, usa el 7B
(`ollama pull qwen2.5:7b-instruct-q4_K_M`) donde los ejemplos usen el grande.

### 4. SearXNG (opcional)

Solo necesario para la búsqueda soberana (`03_busqueda_searxng.py`). Si vas a
usar el buscador público (`02_busqueda_web.py`), salta este paso.

En Mac, **arranca primero Docker Desktop** (espera a que diga «running»). En
Ubuntu, con el grupo `docker` ya aplicado, no hay nada extra. Luego:

```bash
cd searxng
docker compose up -d
```

Comprobación:

```bash
curl -s 'http://localhost:8888/search?q=test&format=json' | head -c 200
```

Si devuelve JSON con resultados, está listo (`docker compose down` para
detenerlo). **El `secret_key` de `searxng/config/settings.yml` está redactado**:
genera el tuyo antes de usarlo en serio:

```bash
python3 -c 'import secrets; print(secrets.token_hex(32))'
```

### 5. Base de datos de demo

Necesaria a partir de `07_expedientes.py`. Igual en ambas plataformas:

```bash
python crear_expedientes_db.py
```

Crea `expedientes.db` (SQLite) en la raíz, con datos sintéticos suficientes para
los ejemplos.

### 6. Comprobación final

Con el `.venv` activado y Ollama corriendo:

```bash
python 01_minimo.py
```

El modelo emite una llamada a herramienta, el código la ejecuta y el modelo
responde con el resultado. Si lo ves, el setup está completo.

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

## Problemas frecuentes

**Comunes a las dos plataformas:**

- **`ollama: command not found`.** El instalador falló o el `PATH` no se
  recargó. Abre una terminal nueva; si persiste, repite el paso 3.
- **`model not found`.** Olvidaste `ollama pull <modelo>`. Lista lo que tienes
  con `ollama list`.
- **El modelo va lentísimo (segundos por palabra).** Casi seguro corre en CPU.
  Verifica con `ollama ps` durante una consulta.
- **Respuestas extrañas, con caracteres raros o llamadas a herramienta como
  texto.** Es una *llamada fugada*; el código del curso ya las recupera. Aun
  así, usa el modelo *instruct* (`qwen2.5:14b-instruct-q4_K_M`), no un *coder*:
  los *coder* tienden a escribir las llamadas como texto y enrutan peor.

**En Mac:**

- **`Connection refused` en `localhost:11434`.** El *daemon* no está arrancado:
  `brew services restart ollama` (o abre la app si instalaste por `.dmg`).
- **El 14B se desborda a CPU aun con RAM de sobra.** Apple Silicon asigna a la
  GPU ~70 % de la RAM total (con 16 GB son ~11 GB, justito para 9 GB más el
  contexto). Cierra aplicaciones y vuelve a probar; si insiste, baja al 7B.
- **Docker no levanta SearXNG.** Asegúrate de que Docker Desktop está arrancado
  (icono en la barra de menú con texto «running»).

**En Ubuntu:**

- **`Connection refused` en `localhost:11434`.** `sudo systemctl start ollama`
  (y `enable` para que arranque al encender).
- **El modelo va en CPU aunque tengo GPU NVIDIA.** Confirma los drivers con
  `nvidia-smi` y reinicia el servicio: `sudo systemctl restart ollama`.
- **`docker: permission denied`.** No estás en el grupo `docker`: hiciste
  `usermod -aG docker $USER` pero hace falta cerrar sesión y volver a entrar
  (o reiniciar) para que aplique.

## Licencia

Código bajo licencia **MIT** (ver `LICENSE`). El texto del libro es otra cosa:
© 2026 Joaquín Herrero Pintado, todos los derechos reservados.
