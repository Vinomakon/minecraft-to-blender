"""Settings and operators."""
import json
import os

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty,
                       PointerProperty, StringProperty)

from . import lighting, scene
from .core import detect, handover, obj
from .core.job import Job, Settings, dimension_label, probe
from .core.mesher import Mesh
from .core.world import WorldError

# Blender needs references to dynamic enum strings kept alive.
_worlds = []
_dimensions = []


def world_items(self, context):
    if not _worlds:
        refresh_worlds()
    return _worlds


def refresh_worlds():
    _worlds[:] = [("NONE", "Choose a world...", "Or set a folder below")]
    last = None
    for g in detect.groups():
        if last != g.instance.label:        # an entry without identifier is a heading
            last = g.instance.label
            _worlds.append(("", last, ""))
        _worlds.extend((p, os.path.basename(p), p) for p in g.worlds)


def dimension_items(self, context):
    if not _dimensions and self.world_path and not self.error:
        # After opening a .blend the list is empty while a world is still set.
        try:
            read_dimensions(probe(bpy.path.abspath(self.world_path)).dimensions)
        except (WorldError, OSError):
            pass
    if not _dimensions:
        _dimensions.append(("minecraft:overworld", "Overworld", ""))
    return _dimensions


def read_dimensions(keys):
    _dimensions[:] = [(k, dimension_label(k), k) for k in keys]


def world_picked(self, context):
    if self.world_pick != "NONE":
        self.world_path = self.world_pick


def world_changed(self, context):
    """Read the world's basics and find the game folder that belongs to it."""
    self.info = self.error = self.game_dir = self.jar = ""
    self.packs.clear()
    _dimensions.clear()
    self.skip_mods, self.picked = "", False
    if not self.world_path:
        return
    try:
        world = probe(bpy.path.abspath(self.world_path))
    except WorldError as e:
        self.error = str(e)
        return
    except OSError as e:
        self.error = f"Cannot read this folder: {e.strerror}"
        return
    read_dimensions(world.dimensions)
    self.dimension = world.dimension
    self.version = world.version
    self.center_x, self.center_z = world.center
    self.time = world.time
    self.info = f"{world.name}  |  Minecraft {world.version or 'version unknown'}"
    self.game_dir = world.game_dir    # triggers game_dir_changed


def light_changed(self, context):
    """One of the light switches: act on everything that is imported already."""
    if self.block_lights or self.sun_and_sky:
        make_control(self.id_data)
    apply_light(context, self.id_data)


def make_control(scene):
    s = scene.mcb
    had = lighting.control(scene)
    ctl = lighting.make_control(scene, {name: getattr(s, name) for name in lighting.CONTROLS})
    if not had and s.world_path and not s.error:
        ctl["mc_time_of"] = os.path.normpath(bpy.path.abspath(s.world_path))     # a time set before the import stays
    return ctl


def apply_light(context, scene):
    s = scene.mcb
    style = s.light_style if s.block_lights else ""
    lighting.switch(scene, style, s.lamp_shadows, s.sun_and_sky)
    if context.window_manager and context.scene == scene:
        lighting.switch_views(context, style == "lamps", s.sun_and_sky)


def game_dir_changed(self, context):
    self.packs.clear()
    folder = bpy.path.abspath(self.game_dir) if self.game_dir else ""
    for name, path, active in detect.packs(folder):
        p = self.packs.add()
        p.name, p.path, p.enabled = name, path, active
    jar, _, _ = detect.pick_jar(self.version, folder)
    self.jar = jar or ""


class MCB_Pack(bpy.types.PropertyGroup):
    path: StringProperty()
    enabled: BoolProperty(name="Use", description="Use this resource pack")


class MCB_Settings(bpy.types.PropertyGroup):
    world_pick: EnumProperty(name="World", items=world_items, update=world_picked,
                             description="Worlds found on this computer, by launcher and instance")
    world_path: StringProperty(name="Folder", subtype="DIR_PATH", update=world_changed,
                               description="World folder, the one that contains level.dat")
    dimension: EnumProperty(name="Dimension", items=dimension_items)
    version: StringProperty()
    info: StringProperty()
    error: StringProperty()

    center_x: IntProperty(name="X", description="Centre of the area, in Minecraft coordinates (F3)")
    center_z: IntProperty(name="Z", description="Centre of the area, in Minecraft coordinates (F3)")
    size: IntProperty(name="Size X", default=128, min=1, soft_max=1024, max=8192,
                      description="Blocks from west to east")
    length: IntProperty(name="Z", default=0, min=0, soft_max=1024, max=8192,
                        description="Blocks from north to south. 0 means the same as X")
    y_min: IntProperty(name="From Y", default=40, min=-2048, max=2047,
                       description="Lowest layer. Raise it to leave out caves")
    y_max: IntProperty(name="To Y", default=319, min=-2048, max=2047, description="Highest layer")

    game_dir: StringProperty(name="Game Folder", subtype="DIR_PATH", update=game_dir_changed,
                             description="Folder with 'mods' and 'resourcepacks'. Found by itself for normal worlds")
    jar: StringProperty(name="Game Jar", subtype="FILE_PATH",
                        description="Minecraft version file that holds the default models and textures")
    use_mods: BoolProperty(name="Use Mods", default=True,
                           description="Load models and textures from the mods folder")
    packs: CollectionProperty(type=MCB_Pack)
    pack_index: IntProperty()
    fluids: BoolProperty(name="Water and Lava", default=True)
    small: BoolProperty(name="Small Blocks", default=True,
                        description="Plants, torches, rails, buttons and other small blocks")
    split: BoolProperty(name="Split Objects", default=True,
                        description="One object per 8 x 8 chunks. Off: a single object")
    origin: EnumProperty(name="Zero Point", items=[
        ("area", "Area Centre", "The middle of the area is at 0, 0 in Blender"),
        ("world", "As in Game", "Blender shows Minecraft's own coordinates: X, and Z as minus Y")])
    block_lights: BoolProperty(name="Block Lights", default=False, update=light_changed,
                               description="Torches, lava and other glowing blocks give light. Works for finished imports too")
    # The numbers are what a .blend keeps, so they stay as they were when Lamps came first.
    light_style: EnumProperty(name="Style", default="painted", update=light_changed, items=[
        ("painted", "In-Game", "The light that Minecraft saved is painted on the blocks. Fast with any number of torches, "
                               "but without shadows, and it does not reach other objects", "NONE", 1),
        ("lamps", "Lamps", "Real lamps that light up the whole scene and cast shadows in renders", "NONE", 0)])
    lamp_shadows: BoolProperty(name="Shadows in View", default=False, update=light_changed,
                               description="Show the shadows of the lamps in the 3D view too. This makes turning the view "
                                           "slow. Renders always have them")
    max_lights: IntProperty(name="Most Lamps", default=500, min=1, soft_max=2000, max=20000,
                            description="For the next import. With more glowing blocks than this, some share a lamp and "
                                        "the faintest get none")
    sun_and_sky: BoolProperty(name="Sun, Moon, Sky", default=False, update=light_changed,
                              description="Minecraft's sky and day, for finished imports too. The scene's own world comes "
                                          "back when you switch this off")
    map_time: IntProperty(default=-1, min=-1, max=23999, description="Time of day from the map. -1 is the time of the world")
    # What the panel shows, and the controls start with, while the scene has no controls yet
    time: FloatProperty(name="Time", default=6000, max=24000, min=0, precision=0)
    block_light: FloatProperty(name="Strength", default=1, min=0, max=4)
    sun_and_moon: FloatProperty(name="Sun", default=1, min=0, max=4)
    sky_light: FloatProperty(name="Sky", default=1, min=0, max=4)
    sun_tilt: FloatProperty(name="Tilt", default=0, min=-60, max=60)
    skip_mods: StringProperty(description="Mods that are left out, as a JSON list of file names")
    picked: BoolProperty(description="The settings come from the map")


class MCB_OT_refresh(bpy.types.Operator):
    bl_idname = "mcb.refresh"
    bl_label = "Refresh Worlds"
    bl_description = "Search for worlds again and reload the selected one"

    def execute(self, context):
        refresh_worlds()
        s = context.scene.mcb
        s.world_path = s.world_path
        return {"FINISHED"}


class MCB_OT_folder_add(bpy.types.Operator):
    bl_idname = "mcb.folder_add"
    bl_label = "Add Folder"
    bl_description = ("Add worlds from another place: an instance, a launcher's instances folder, a saves folder "
                      "or a single world. The app remembers it too")
    directory: StringProperty(subtype="DIR_PATH")

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        try:
            found = detect.add_folder(bpy.path.abspath(self.directory))
        except OSError as e:
            self.report({"ERROR"}, f"Cannot remember this folder: {e.strerror}")
            return {"CANCELLED"}
        if not found:
            self.report({"ERROR"}, "No worlds found in this folder")
            return {"CANCELLED"}
        refresh_worlds()
        context.scene.mcb.world_path = max(found, key=lambda g: g.played).worlds[0]
        return {"FINISHED"}


class MCB_OT_pack_move(bpy.types.Operator):
    bl_idname = "mcb.pack_move"
    bl_label = "Move Resource Pack"
    bl_description = "Packs lower in the list win over the ones above"
    up: BoolProperty()

    def execute(self, context):
        s = context.scene.mcb
        to = s.pack_index + (-1 if self.up else 1)
        if 0 <= to < len(s.packs):
            s.packs.move(s.pack_index, to)
            s.pack_index = to
        return {"FINISHED"}


class MCB_OT_pack_add(bpy.types.Operator):
    bl_idname = "mcb.pack_add"
    bl_label = "Add Resource Pack"
    bl_description = "Add a resource pack (.zip) or mod (.jar) from anywhere"
    filepath: StringProperty(subtype="FILE_PATH")
    filter_glob: StringProperty(default="*.zip;*.jar", options={"HIDDEN"})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        p = context.scene.mcb.packs.add()
        p.path = self.filepath
        p.name, p.enabled = os.path.basename(self.filepath), True
        return {"FINISHED"}


def job_settings(s):
    def path(p):
        return bpy.path.abspath(p) if p else ""
    return Settings(path(s.world_path), s.dimension, s.center_x, s.center_z, s.size, s.y_min, s.y_max,
                    path(s.jar), path(s.game_dir), s.use_mods,
                    [(p.name, path(p.path)) for p in s.packs if p.enabled], s.fluids,
                    width=s.size, length=s.length or s.size, small=s.small, skip_mods=skipped_mods(s),
                    origin=s.origin, split=s.split, block_lights=s.block_lights, light_style=s.light_style,
                    max_lights=s.max_lights, sun_and_sky=s.sun_and_sky, time=s.map_time)


def skipped_mods(s):
    return json.loads(s.skip_mods) if s.skip_mods else []


def apply_settings(s, new):
    """Fill the panel with Settings `new`, so that it shows them and Import uses them."""
    # Either one reads the world and resets the rest.
    if new.world_path in [w[0] for w in world_items(s, None)]:
        s.world_pick = new.world_path
    else:
        s.world_path = new.world_path
    if s.error:
        return
    x0, _, z0, x1, _, z1 = new.bounds()
    try:
        s.dimension = new.dimension
    except TypeError:
        pass                            # this world has no such dimension any more
    s.center_x, s.center_z, s.size, s.length = new.center_x, new.center_z, x1 - x0, z1 - z0
    s.y_min, s.y_max = new.y_min, new.y_max
    s.jar, s.use_mods, s.fluids, s.small, s.split = new.jar, new.use_mods, new.fluids, new.small, new.split
    s.light_style = new.light_style if new.light_style in ("lamps", "painted") else "painted"
    s.block_lights, s.sun_and_sky = new.block_lights, new.sun_and_sky
    s.map_time = max(-1, min(new.time, 23999))
    s.origin = new.origin if new.origin in ("area", "world") else "area"
    s.skip_mods = json.dumps(new.skip_mods) if new.skip_mods else ""
    on = [tuple(p) for p in new.packs]
    off = [(p.name, p.path) for p in s.packs if (p.name, p.path) not in on]
    s.packs.clear()
    for rows, enabled in ((off, False), (on, True)):
        for name, path in rows:
            p = s.packs.add()
            p.name, p.path, p.enabled = name, path, enabled
    s.picked = True


def start_settings(s):
    """What the map begins with. Empty: it takes the last choice."""
    if not s.world_path or s.error:
        return {}
    new = job_settings(s)
    if not s.picked:
        try:
            center = probe(new.world_path).center
        except (WorldError, OSError):
            return {}
        if (new.center_x, new.center_z, new.width, new.length, new.y_min, new.y_max) == (*center, 128, 128, 40, 319):
            new.width = new.length = 0      # nobody chose this area, so the map looks for a good one
    return handover.pack(new)


class Steps:
    """Runs `finish_job` after reading the world, a bit at a time so that Blender stays alive."""
    verb = ""
    light = False       # does it need the light in the save?
    note = ""           # added to the message at the end
    _timer = None

    @classmethod
    def poll(cls, context):
        s = context.scene.mcb
        return bool(s.world_path and not s.error)

    def steps(self, context):
        job = Job(job_settings(context.scene.mcb), self.light)
        try:
            for done in job.run():
                yield 0.7 * done
            for done in self.finish_job(context, job):
                yield 0.7 + 0.3 * done
            self.write_report(job)
        finally:
            job.close()

    def write_report(self, job):
        lines, summary, wrong = job.report()
        text = bpy.data.texts.get("MC import report") or bpy.data.texts.new("MC import report")
        text.clear()
        text.write("\n".join(lines))
        print("\n".join(lines[:60]))
        summary += self.note
        if wrong:
            summary += " (see text 'MC import report')"
        self.report({"WARNING" if wrong else "INFO"}, summary)

    def run_now(self, context):
        try:
            for _ in self.steps(context):
                pass
        except (WorldError, OSError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}

    def run_modal(self, context):
        self._steps = self.steps(context)
        wm = context.window_manager
        self._timer = wm.event_timer_add(0.01, window=context.window)
        wm.progress_begin(0, 100)
        wm.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "ESC":
            self._steps.close()
            self.finish(context)
            self.report({"INFO"}, f"{self.verb} stopped")
            return {"CANCELLED"}
        if event.type != "TIMER":
            return {"RUNNING_MODAL"}
        try:
            done = next(self._steps)
            context.window_manager.progress_update(int(done * 100))
            context.workspace.status_text_set(f"{self.verb}: {done:.0%}   (Esc to stop)")
            return {"RUNNING_MODAL"}
        except StopIteration:
            self.finish(context)
            return {"FINISHED"}
        except (WorldError, OSError) as e:
            self.finish(context)
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        except Exception:
            self.finish(context)
            raise

    def finish(self, context):
        context.window_manager.event_timer_remove(self._timer)
        context.window_manager.progress_end()
        context.workspace.status_text_set(None)


class MCB_OT_import(Steps, bpy.types.Operator):
    bl_idname = "mcb.import_world"
    bl_label = "Import"
    bl_description = "Import the selected area. Press Esc to stop"
    bl_options = {"REGISTER", "UNDO"}
    verb = "Import"
    light = True

    def finish_job(self, context, job):
        mesher, name, s = job.mesher, job.world.name, job.settings
        ctl, group = make_control(context.scene), lighting.light_group()
        materials = [scene.build_material(tex, job.assets.texture(tex), tex in mesher.tinted,
                                          mesher.glow.get(tex, 0), group, mesher.flat.get(tex, False))
                     for tex in mesher.materials]
        yield 0.3
        coll = bpy.data.collections.new(name)
        context.scene.collection.children.link(coll)
        coll["mc_origin"] = job.origin.tolist()
        objects = []
        x, _, z = job.origin.tolist()
        place = (x, -z, 0) if job.settings.origin == "world" else (0, 0, 0)
        parts = [(f"{name} {tx},{tz}", mesh) for (tx, tz), mesh in job.meshes]
        if not job.settings.split:
            parts = [(name, Mesh.joined([mesh for _, mesh in parts]))]
        for i, (title, mesh) in enumerate(parts):
            objects.append(scene.build_object(title, mesh, materials, coll, place))
            yield 0.3 + 0.7 * (i + 1) / len(parts)
        context.view_layer.update()
        tags = {"mc_world": job.world.path, "mc_dimension": mesher.dim.key, "mc_origin": job.origin.tolist()}
        for key, value in tags.items():
            coll[key] = value
        if scene.hide_older(context.scene, coll, objects, name):
            self.note += ". The earlier import of this place is hidden"
        lighting.forget_lamps(context.scene, tags["mc_world"], tags["mc_dimension"], s.bounds())
        # Everything is made at once, so that the switches in the panel need no new import.
        lamps = mesher.lamps(s.max_lights)
        if lamps:
            number = lighting.add_lamps(ctl, coll, lamps, place, tags)
            if s.block_lights and s.light_style == "lamps":
                self.note += f", {number:,} lamps for {mesher.source_count:,} glowing blocks"
        lighting.make_sky(context.scene, job, scene.load_image)
        context.scene.mcb.map_time = -1         # used up: from now on the time is set in the panel
        context.view_layer.update()
        scene.show(context, objects)
        apply_light(context, context.scene)
        context.view_layer.update()

    def execute(self, context):
        return self.run_now(context)

    def invoke(self, context, event):
        return self.run_modal(context)


class MCB_OT_export_obj(Steps, bpy.types.Operator):
    bl_idname = "mcb.export_obj"
    bl_label = "Export OBJ"
    bl_description = "Save the selected area as an OBJ file for other 3D programs, without importing it here"
    verb = "Export"
    filepath: StringProperty(subtype="FILE_PATH")
    filter_glob: StringProperty(default="*.obj", options={"HIDDEN"})
    sharp: BoolProperty(name="Sharp Pixels", default=True,
                        description="Enlarge small textures, so that other programs don't blur them")

    def finish_job(self, context, job):
        return obj.write(self.filepath, job, self.sharp)

    def invoke(self, context, event):
        world = bpy.path.abspath(context.scene.mcb.world_path)
        self.filepath = obj.safe_name(os.path.basename(os.path.normpath(world))) + ".obj"
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        self.filepath = bpy.path.ensure_ext(bpy.path.abspath(self.filepath), ".obj")
        return self.run_now(context) if bpy.app.background else self.run_modal(context)


class SkyOperator:
    """Something that needs the light controls of the scene."""
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return lighting.control(context.scene) is not None


class MCB_OT_time(SkyOperator, bpy.types.Operator):
    bl_idname = "mcb.time"
    bl_label = "Set Time of Day"
    bl_description = "Go to this time of day"
    ticks: FloatProperty()

    def execute(self, context):
        ctl = lighting.control(context.scene)
        ctl["time"] = self.ticks
        ctl.update_tag()
        return {"FINISHED"}


class MCB_OT_day_play(SkyOperator, bpy.types.Operator):
    bl_idname = "mcb.day_play"
    bl_label = "Animate Day"
    bl_description = "One day and night over all frames of the scene, starting at the present time. It repeats without a jump"

    def execute(self, context):
        lighting.play_day(context.scene, lighting.control(context.scene))
        return {"FINISHED"}


class MCB_OT_day_stop(SkyOperator, bpy.types.Operator):
    bl_idname = "mcb.day_stop"
    bl_label = "Stop Animation"
    bl_description = "Delete the keyframes of the time and stay at the present time"

    def execute(self, context):
        lighting.stop_day(lighting.control(context.scene))
        return {"FINISHED"}


CLASSES = (MCB_Pack, MCB_Settings, MCB_OT_refresh, MCB_OT_folder_add, MCB_OT_pack_move, MCB_OT_pack_add, MCB_OT_import,
           MCB_OT_export_obj, MCB_OT_time, MCB_OT_day_play, MCB_OT_day_stop)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.mcb = PointerProperty(type=MCB_Settings)


def unregister():
    del bpy.types.Scene.mcb
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
