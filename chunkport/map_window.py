"""The map window: opens it, waits for the choice without holding up Blender, and starts the import."""
import atexit

import bpy

from . import ops
from .core import picker

EVERY = 0.25        # seconds between two looks


class Now:
    """What is going on. There is one map per Blender, whatever file is open."""
    map = setup = None
    error = ""
    broken = False      # did the map window itself fail?


now = Now()
ready = picker.ready


def redraw():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def look():
    """Runs a few times a second while something is going on."""
    if now.setup:
        before = now.setup.message
        state = now.setup.poll()
        if state != "running":
            setup, now.setup = now.setup, None
            now.error = setup.error
            setup.stop()
            if state == "done":
                open_map()
            redraw()
        elif now.setup.message != before:
            redraw()
    if now.map and now.map.poll() != "running":
        window, now.map = now.map, None
        now.error, now.broken = window.error, window.state == "failed"
        redraw()
        if window.choice:
            take(window.choice)
        # The window closes by itself after a choice. Its folder has no use any more.
        window.stop()
    return EVERY if now.map or now.setup else None


def watch():
    if not bpy.app.timers.is_registered(look):
        bpy.app.timers.register(look, first_interval=EVERY, persistent=True)


def open_map():
    now.error, now.broken = "", False
    now.map = picker.Map(ops.start_settings(bpy.context.scene.mcb))
    watch()
    redraw()


def take(choice):
    """Fill the panel with the choice and import it, in the biggest 3D view if there is one."""
    windows = bpy.context.window_manager.windows
    views = [(a.width * a.height, w, a) for w in windows for a in w.screen.areas if a.type == "VIEW_3D"]
    if views:
        _, window, area = max(views, key=lambda v: v[0])
        place = {"window": window, "area": area, "region": next(r for r in area.regions if r.type == "WINDOW")}
    else:
        place = {"window": windows[0]}
    try:
        with bpy.context.temp_override(**place):
            s = bpy.context.scene.mcb
            ops.apply_settings(s, choice)
            if not s.error:
                bpy.ops.mcb.import_world("INVOKE_DEFAULT")
    except RuntimeError as e:
        now.error = f"The import could not start: {e}"


class MCB_OT_map_open(bpy.types.Operator):
    bl_idname = "mcb.map_open"
    bl_label = "Choose on Map"
    bl_description = "Choose world, area, height and options in a window with a map and a 3D view, then import them"

    def execute(self, context):
        if now.map:
            now.map.show()
        else:
            open_map()
        return {"FINISHED"}


class MCB_OT_map_setup(bpy.types.Operator):
    bl_idname = "mcb.map_setup"
    bl_label = "Download and Set Up the Map"
    bl_description = "Downloads PySide6 and numpy from pypi.org into a folder of their own. Needed once"

    def execute(self, context):
        if now.setup or now.map:
            return {"CANCELLED"}
        if not bpy.app.online_access:
            now.error = ("Blender is not allowed to go online. Switch on 'Allow Online Access' in "
                         "Preferences > System, then press the button again")
            redraw()
            return {"CANCELLED"}
        now.error, now.broken = "", False
        now.setup = picker.Setup()
        watch()
        redraw()
        return {"FINISHED"}


class MCB_OT_map_stop(bpy.types.Operator):
    bl_idname = "mcb.map_stop"
    bl_label = "Stop the Setup"

    def execute(self, context):
        close()
        redraw()
        return {"FINISHED"}


def close():
    """Ends whatever runs."""
    for name in ("setup", "map"):
        program = getattr(now, name)
        if program:
            setattr(now, name, None)
            program.stop()


CLASSES = (MCB_OT_map_open, MCB_OT_map_setup, MCB_OT_map_stop)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    atexit.register(close)


def unregister():
    atexit.unregister(close)
    if bpy.app.timers.is_registered(look):
        bpy.app.timers.unregister(look)
    close()
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
