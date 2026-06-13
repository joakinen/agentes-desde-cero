---
name: resumen-cartera
description: Resume la cartera de expedientes (cuántos hay por estado y por tipo). Úsala para preguntas panorámicas tipo "cómo está el registro" o "cuántos expedientes abiertos hay".
---

# Resumen de cartera

Objetivo: dar una foto agregada del registro, no el detalle de un expediente.

Pasos:
1. Llama a `buscar_expedientes` sin filtros (o con `limite` alto) para traer la
   lista de expedientes.
2. Cuenta cuántos hay por ESTADO (abierto, en_tramite, cerrado, archivado) y por
   TIPO (inspeccion, licencia, incidente, sancion).
3. Devuelve un resumen en texto plano: primero los totales por estado, luego por
   tipo. No incluyas el detalle expediente a expediente.
4. No inventes números: si un recuento es 0, dilo.
