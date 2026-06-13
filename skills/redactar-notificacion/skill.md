---
name: redactar-notificacion
description: Redacta una notificación formal al responsable de un expediente, siguiendo la plantilla oficial del registro. Úsala cuando se pida "notificar", "redactar el aviso oficial" o "escribir a el/la responsable" de un expediente concreto.
recursos: plantilla.txt
---

# Redactar una notificación formal

Objetivo: producir el BORRADOR de una notificación oficial para el responsable de
un expediente, con el formato y las fórmulas exactas del registro.

Pasos:
1. Llama a `detalle_expediente` con el código indicado para obtener responsable,
   tipo, fecha de apertura y título.
2. Carga la PLANTILLA oficial con `cargar_recurso` (skill="redactar-notificacion",
   fichero="plantilla.txt"). No te inventes el formato: usa el de la plantilla.
3. Rellena los huecos {entre llaves} de la plantilla con los datos del expediente.
4. Devuelve SOLO el texto de la notificación rellena, listo para revisión humana.
   No la envíes (no hay herramienta de envío y no debe haberla).
