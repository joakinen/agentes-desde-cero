---
name: revisar-expediente
description: Revisa UN expediente concreto a partir de su código (ej. EXP-2025-008) y señala su estado y posibles puntos de atención. Úsala cuando la pregunta es sobre un expediente identificado por su código.
---

# Revisar un expediente

Objetivo: una revisión breve de un expediente identificado por su código.

Pasos:
1. Llama a `detalle_expediente` con el código indicado.
2. Si no existe, dilo claramente y para (no inventes datos).
3. Resume en pocas líneas: estado, tipo, responsable, fecha de apertura y, si
   procede, un punto de atención (p. ej. lleva mucho tiempo abierto, falta
   responsable asignado).
4. Devuelve la revisión en texto plano. No redactes ninguna notificación: para
   eso existe otra skill distinta.
