"""Script que se ejecuta DENTRO de Blender (no con el Python del sistema).

    blender -b [escena.blend] --disable-autoexec --python procesar.py -- \
        --entrada modelo.stl --render salida.png --stl salida.stl ...

Hace dos cosas, ambas opcionales:
  --render RUTA   renderiza la escena a PNG
  --stl RUTA      exporta las mallas a STL en milímetros (para el slicer)

Si la entrada es una malla suelta (.stl/.obj/.glb/.ply), monta una escena
mínima: la importa, pone luz y una cámara que la encuadra.
"""
import argparse
import math
import sys

import bpy
from mathutils import Vector

MALLAS = {".stl", ".obj", ".glb", ".gltf", ".ply"}


def argumentos():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--entrada", required=True)
    p.add_argument("--render")
    p.add_argument("--stl")
    p.add_argument("--ancho", type=int, default=1280)
    p.add_argument("--alto", type=int, default=720)
    p.add_argument("--muestras", type=int, default=32)
    # EEVEE y Workbench necesitan OpenGL/GPU; en un servidor sin GPU solo funciona Cycles.
    p.add_argument("--motor", default="CYCLES", choices=["CYCLES", "BLENDER_WORKBENCH", "BLENDER_EEVEE"])
    p.add_argument("--objeto", help="Nombre del objeto a exportar (por defecto, todas las mallas)")
    return p.parse_args(argv)


def operador(*nombres):
    """Devuelve el primer operador que exista: los nombres cambian entre versiones de Blender."""
    for nombre in nombres:
        modulo, op = nombre.split(".")
        f = getattr(getattr(bpy.ops, modulo), op)
        try:
            f.get_rna_type()
            return f
        except (KeyError, AttributeError):
            continue
    raise RuntimeError(f"Ninguno de estos operadores existe en esta versión: {nombres}")


def importar(ruta):
    ext = "." + ruta.rsplit(".", 1)[-1].lower()
    # Escena vacía: fuera el cubo, la cámara y la luz por defecto.
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    if ext == ".stl":
        operador("wm.stl_import", "import_mesh.stl")(filepath=ruta)
        # Un STL viene en mm por convención; Blender trabaja en metros.
        for o in bpy.context.selected_objects:
            o.scale = (0.001, 0.001, 0.001)
    elif ext == ".obj":
        operador("wm.obj_import")(filepath=ruta)
    elif ext in (".glb", ".gltf"):
        operador("import_scene.gltf")(filepath=ruta)
    elif ext == ".ply":
        operador("wm.ply_import", "import_mesh.ply")(filepath=ruta)
    else:
        raise ValueError(f"Formato no soportado: {ext}")
    bpy.context.view_layer.update()


def mallas(nombre=None):
    objs = [o for o in bpy.context.scene.objects if o.type == "MESH" and not o.hide_render]
    if nombre:
        objs = [o for o in objs if o.name == nombre]
        if not objs:
            raise ValueError(f"No hay ningún objeto de malla llamado {nombre!r}")
    if not objs:
        raise ValueError("La escena no tiene mallas")
    return objs


def caja(objs):
    puntos = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    mn = Vector((min(p.x for p in puntos), min(p.y for p in puntos), min(p.z for p in puntos)))
    mx = Vector((max(p.x for p in puntos), max(p.y for p in puntos), max(p.z for p in puntos)))
    return mn, mx


def preparar_escena(objs):
    """Cámara que encuadra las mallas y luz, solo si la escena no las tiene."""
    escena = bpy.context.scene
    mn, mx = caja(objs)
    centro, radio = (mn + mx) / 2, max((mx - mn).length / 2, 1e-4)

    if escena.camera is None:
        cam_datos = bpy.data.cameras.new("Camara")
        cam = bpy.data.objects.new("Camara", cam_datos)
        escena.collection.objects.link(cam)
        escena.camera = cam
        direccion = Vector((1.0, -1.2, 0.8)).normalized()
        distancia = radio / math.sin(cam_datos.angle / 2) * 1.15
        cam.location = centro + direccion * distancia
        cam.rotation_euler = (centro - cam.location).to_track_quat("-Z", "Y").to_euler()
        cam_datos.clip_start, cam_datos.clip_end = distancia / 100, distancia * 10

    if not any(o.type == "LIGHT" for o in escena.objects):
        sol = bpy.data.objects.new("Sol", bpy.data.lights.new("Sol", type="SUN"))
        sol.data.energy = 3.0
        sol.rotation_euler = (math.radians(50), 0, math.radians(30))
        escena.collection.objects.link(sol)
        if escena.world is None:
            escena.world = bpy.data.worlds.new("Mundo")
        escena.world.color = (0.05, 0.05, 0.06)


def render(args, salida):
    escena = bpy.context.scene
    r = escena.render
    r.engine = args.motor
    r.resolution_x, r.resolution_y, r.resolution_percentage = args.ancho, args.alto, 100
    r.image_settings.file_format = "PNG"
    r.filepath = salida
    if args.motor == "CYCLES":
        escena.cycles.device = "CPU"   # cambia a GPU si el worker tiene una
        escena.cycles.samples = args.muestras
    try:
        bpy.ops.render.render(write_still=True)
    except RuntimeError as e:
        # Algunos Blender empaquetados (p. ej. el de Ubuntu) vienen sin OpenImageDenoise.
        if "Denoise" not in str(e):
            raise
        escena.cycles.use_denoising = False
        bpy.ops.render.render(write_still=True)


def exportar_stl(objs, salida):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    # 1 unidad de Blender = scale_length metros. El slicer espera milímetros.
    escala = 1000.0 * bpy.context.scene.unit_settings.scale_length
    try:  # exportador nuevo (Blender 4.1+)
        operador("wm.stl_export")(filepath=salida, export_selected_objects=True,
                                  global_scale=escala, apply_modifiers=True)
    except RuntimeError:  # exportador clásico (hasta 4.1)
        operador("export_mesh.stl")(filepath=salida, use_selection=True,
                                    global_scale=escala, use_mesh_modifiers=True)


def main():
    args = argumentos()
    if not bpy.data.filepath:  # no se abrió un .blend: la entrada es una malla
        importar(args.entrada)
    objs = mallas(args.objeto)
    if args.render:
        preparar_escena(mallas())
        render(args, args.render)
    if args.stl:
        exportar_stl(objs, args.stl)
    print("PROCESAR_OK")


try:
    main()
except Exception as e:  # que Blender salga con error y el worker lo vea
    print(f"PROCESAR_ERROR: {e}", file=sys.stderr)
    sys.exit(1)
