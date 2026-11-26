# Blender como servicio web (con impresión 3D)

Prueba de concepto: una API web que recibe un modelo 3D, lo **renderiza con
Blender** y, si se le pide, lo **lamina** (G-code) y lo hace llegar a una
**impresora 3D en tu casa**.

No es un fork de Blender. Blender ya trae lo necesario para usarse sin
interfaz (`blender -b` + su API de Python), así que se **envuelve tal cual**.
Así cada versión nueva de Blender sirve sin mantener parches propios.

```
             NUBE                                          TU CASA
┌──────────────────────────────────────┐        ┌──────────────────────────────┐
│ Cliente ─HTTP─▶ API (FastAPI)         │        │  agente_local/agente.py      │
│                   │ encola            │◀─HTTPS─│  (pregunta cada 5 s:         │
│                   ▼                   │ saliente│   «¿hay algo que imprimir?»)│
│           SQLite (cola de trabajos)   │        │            │                 │
│                   ▲                   │        │            ▼                 │
│ worker.py ─┬─ Blender  → render.png   │        │  Impresora: OctoPrint,       │
│            └─ PrusaSlicer → .gcode    │        │  Klipper/Moonraker o carpeta │
└──────────────────────────────────────┘        └──────────────────────────────┘
```

La impresora no está expuesta a internet: el agente local solo hace peticiones
**salientes** a la nube. No hay que abrir puertos en el router.

## Qué hay

| Archivo | Qué hace |
|---|---|
| `servidor/app.py` | API REST. Solo encola y sirve archivos; no ejecuta Blender. |
| `servidor/web/index.html` | Página web (un solo archivo, sin dependencias) que usa la API. |
| `servidor/worker.py` | Saca trabajos de la cola: Blender (render + STL) y PrusaSlicer (G-code). |
| `servidor/blender/procesar.py` | Script que corre **dentro** de Blender. Si subes una malla suelta, monta cámara y luz solas. |
| `servidor/perfiles/generico_pla.ini` | Perfil del slicer (cama 220×220, boquilla 0.4, PLA). Cámbialo por el de tu impresora. |
| `agente_local/agente.py` | Corre en tu red y envía el G-code a la impresora. |
| `agente_local/impresoras.py` | Controladores: `carpeta`, `octoprint`, `moonraker`. |

Formatos de entrada: `.blend`, `.stl`, `.obj`, `.glb`/`.gltf`, `.ply`.

## Arrancar el servidor

Con Docker (recomendado; trae Blender y PrusaSlicer):

```bash
cd blender_servicio
cp .env.ejemplo .env          # pon tus propios tokens
docker compose up --build
```

Sin Docker (Ubuntu 24.04):

```bash
sudo apt install blender prusa-slicer
pip install -r servidor/requirements.txt
cd servidor
export API_TOKEN=... AGENTE_TOKEN=...
uvicorn app:app --port 8000 &
python3 worker.py
```

En la nube, pon delante un proxy con HTTPS (Caddy, nginx, Cloudflare Tunnel…):
los tokens viajan en cabeceras.

## Usar la página web

Abre `http://servidor:8000/`, pega tu `API_TOKEN` y sube un modelo. Verás el
render, el tiempo y el filamento estimados, y un botón **Imprimir**. La página
se actualiza sola cada 3 segundos. El token se guarda en tu navegador, no en la
página.

## Usar la API

Documentación interactiva en `http://servidor:8000/docs`.

```bash
T="Authorization: Bearer $API_TOKEN"

# Solo render
curl -H "$T" -F archivo=@escena.blend -F muestras=64 http://localhost:8000/trabajos

# Render + G-code + cola de impresión
curl -H "$T" -F archivo=@pieza.stl -F imprimir=true http://localhost:8000/trabajos
# -> {"id": "3db5f074ddb5", "estado": "en_cola", ...}

# Estado y resultados
curl -H "$T" http://localhost:8000/trabajos/3db5f074ddb5
curl -H "$T" -O http://localhost:8000/trabajos/3db5f074ddb5/archivos/render.png

# Volver a imprimir un trabajo ya laminado
curl -H "$T" -X POST http://localhost:8000/trabajos/3db5f074ddb5/imprimir
```

| Campo | Por defecto | |
|---|---|---|
| `render` | `true` | Generar `render.png` |
| `imprimir` | `false` | Generar `modelo.stl` + `modelo.gcode` y ponerlo en la cola de impresión |
| `ancho`, `alto` | 1280, 720 | Resolución del render |
| `muestras` | 32 | Muestras de Cycles (más = más limpio y más lento) |
| `motor` | `CYCLES` | EEVEE y Workbench necesitan GPU/OpenGL en el servidor |
| `objeto` | todas las mallas | Qué objeto del `.blend` imprimir |

Estados: `estado` = `en_cola → procesando → listo | error`;
`impresion` = `no → pendiente → enviando → enviada | imprimiendo | error`.
En `detalle` aparece el tiempo estimado y el filamento según el slicer.

**Unidades:** el STL se exporta en milímetros respetando la escala de unidades
de la escena. Un cubo de 2 cm en Blender sale como 20 mm.

## Arrancar el agente en casa

```bash
pip install -r agente_local/requirements.txt
export AGENTE_TOKEN=...

# Sin impresora todavía: deja los G-code en una carpeta (o en la tarjeta SD)
python3 agente_local/agente.py --servidor https://tu-servicio --impresora carpeta --carpeta ~/impresiones

# OctoPrint
python3 agente_local/agente.py --servidor https://tu-servicio --impresora octoprint \
    --url http://192.168.1.50 --api-key TU_CLAVE

# Klipper (Mainsail/Fluidd)
python3 agente_local/agente.py --servidor https://tu-servicio --impresora moonraker --url http://192.168.1.51
```

**Por defecto el agente sube el archivo pero no arranca la impresión.** Imprimir
sin nadie delante es arriesgado: la cama puede no estar libre, o algo puede
despegarse o atascarse. `--iniciar` la arranca sola y `--confirmar` pregunta en
la terminal antes de cada trabajo.

## Elegir impresora (aún no tienes)

Lo que más simplifica la integración es que la impresora tenga una **API local
abierta**:

- **Klipper/Moonraker** o **OctoPrint**: soportadas ya. Muchas Creality, Elegoo,
  Anycubic o Voron se usan así, a veces con una Raspberry Pi.
- **Prusa (MK4, Core One, MINI)** con PrusaLink: API HTTP local. Faltaría un
  controlador de unas 30 líneas.
- **Bambu Lab** en modo LAN: funciona (MQTT + FTPS), pero es más cerrada y
  cambia con el firmware. Además conviene laminar con su perfil oficial en
  OrcaSlicer.

Cuando la tengas, exporta su perfil desde PrusaSlicer u OrcaSlicer y sustituye
`servidor/perfiles/generico_pla.ini` (o apunta `PERFIL_SLICER` a él).

## Seguridad

- `--disable-autoexec`: no se ejecutan los scripts Python que pueda llevar un `.blend`.
- El worker corre sin red (`network_mode: none`), sin root, con límite de memoria y de tiempo.
- Se limitan las extensiones y el tamaño de subida (`MAX_MB`).
- Hay tokens separados para usuarios y para el agente: si roban el del agente,
  solo pueden leer G-code, no subir trabajos.

## Limitaciones conocidas (es una prueba de concepto)

- Renders en CPU. Con GPU NVIDIA, cambia `cycles.device` en `procesar.py` y da
  la GPU al contenedor.
- Se usa SQLite como cola: vale para una máquina. Para varias máquinas, cambia
  a Postgres o Redis.
- No se borran los trabajos antiguos.
- No se valida si la malla es imprimible (cerrada, con soportes…): el slicer
  avisa en `slicer.log`.
