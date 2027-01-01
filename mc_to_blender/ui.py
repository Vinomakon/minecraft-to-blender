"""Sidebar panel: 3D Viewport > N > Minecraft."""
import textwrap

import bpy

from . import lighting, map_window, ops
from .core import sky


class MCB_UL_packs(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, "enabled", text="")
        row.label(text=item.name)


class Panel:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Minecraft"


class Part(Panel):
    """A section that is always there. Without a world it is greyed out."""
    bl_parent_id = "MCB_PT_main"

    def draw(self, context):
        s, layout = context.scene.mcb, self.layout
        layout.use_property_decorate = False
        layout.enabled = bool(s.info and not s.error)
        self.fill(s, layout)


class MCB_PT_main(Panel, bpy.types.Panel):
    bl_label = "Minecraft World"

    def draw(self, context):
        s = context.scene.mcb
        layout = self.layout
        self.draw_map(context, layout)
        col = layout.column(align=True)
        row = col.row(align=True)
        row.prop(s, "world_pick", text="")
        row.operator("mcb.folder_add", text="", icon="ADD")
        row.operator("mcb.refresh", text="", icon="FILE_REFRESH")
        col.prop(s, "world_path", text="")
        if s.error:
            layout.label(text=s.error, icon="ERROR")
        else:
            layout.label(text=s.info or "No world chosen", icon="WORLD")
        col = layout.column(align=True)
        row = col.row(align=True)
        row.scale_y = 1.5
        row.operator("mcb.import_world", icon="IMPORT")
        col.operator("mcb.export_obj", icon="EXPORT")

    @staticmethod
    def draw_map(context, layout):
        """The button for the map, and what is going on with it."""
        now = map_window.now
        box = layout.column(align=True)
        big = box.row()
        big.scale_y = 1.8
        if now.setup:
            row = box.row(align=True)
            row.label(text=now.setup.message, icon="IMPORT")
            row.operator("mcb.map_stop", text="", icon="X")
        elif now.map:
            big.operator("mcb.map_open", text="Show the Open Map", icon="WINDOW")
        elif map_window.ready():
            big.operator("mcb.map_open", text="Choose on Map", icon="WORLD")
        else:
            big.operator("mcb.map_setup", icon="IMPORT")
            box.label(text="Needed once, about 130 MB")
        if now.error:
            wide = max(20, int(context.region.width / context.preferences.system.ui_scale / 7))
            for i, line in enumerate(textwrap.wrap(now.error, wide)):
                box.label(text=line, icon="ERROR" if i == 0 else "BLANK1")
            if map_window.ready() and now.broken:
                box.operator("mcb.map_setup", text="Set Up the Map Again", icon="FILE_REFRESH")


class MCB_PT_area(Part, bpy.types.Panel):
    bl_label = "Area"

    def fill(self, s, layout):
        layout.prop(s, "dimension", text="")
        for title, names in (("Centre", (("center_x", "X"), ("center_z", "Z"))), ("Size", (("size", "X"), ("length", "Z"))),
                             ("Height", (("y_min", "Y"), ("y_max", "to")))):
            line = layout.split(factor=0.22, align=True)
            line.label(text=title)
            row = line.row(align=True)
            for name, text in names:
                row.prop(s, name, text=text)


class MCB_PT_contents(Part, bpy.types.Panel):
    bl_label = "Include"
    bl_options = {"DEFAULT_CLOSED"}

    def fill(self, s, layout):
        col = layout.column(align=True)
        for name in ("fluids", "small", "split"):
            col.prop(s, name)
        col = layout.column(align=True)
        col.label(text="Zero Point")
        col.row(align=True).prop(s, "origin", expand=True)


class MCB_PT_sources(Part, bpy.types.Panel):
    bl_label = "Mods and Packs"
    bl_options = {"DEFAULT_CLOSED"}

    def fill(self, s, layout):
        col = layout.column(align=True)
        col.label(text="Game Folder")
        col.prop(s, "game_dir", text="")
        col.label(text="Game Jar")
        col.prop(s, "jar", text="")
        if s.jar and s.version and s.version not in s.jar:
            col.label(text=f"Not the jar for {s.version}", icon="INFO")
        layout.prop(s, "use_mods")
        left_out = len(ops.skipped_mods(s))
        if s.use_mods and left_out:
            layout.label(text=f"{left_out} mod{'s' * (left_out > 1)} left out on the map", icon="INFO")
        layout.label(text="Packs (last one wins)")
        row = layout.row()
        row.template_list("MCB_UL_packs", "", s, "packs", s, "pack_index", rows=3)
        col = row.column(align=True)
        col.operator("mcb.pack_add", text="", icon="ADD")
        col.operator("mcb.pack_move", text="", icon="TRIA_UP").up = True
        col.operator("mcb.pack_move", text="", icon="TRIA_DOWN").up = False


class MCB_PT_light(Panel, bpy.types.Panel):
    """Always shows the same rows: before and after an import, switched on or off."""
    bl_label = "Light and Sky"
    bl_parent_id = "MCB_PT_main"

    def draw(self, context):
        s, layout = context.scene.mcb, self.layout
        layout.use_property_decorate = False
        ctl = lighting.control(context.scene)

        def control(at, name, text):
            # The controls sit on an object of the scene, where they can have keyframes.
            at.prop(ctl or s, f'["{name}"]' if ctl else name, text=text, slider=True)
        layout.prop(s, "block_lights")
        col = layout.column(align=True)
        col.enabled = s.block_lights
        col.row(align=True).prop(s, "light_style", expand=True)
        control(col, "block_light", "Strength")
        row = col.row(align=True)
        row.enabled = s.light_style == "lamps"
        row.prop(s, "max_lights")
        row = col.row(align=True)
        row.enabled = s.light_style == "lamps"
        row.prop(s, "lamp_shadows")

        layout.separator()
        layout.prop(s, "sun_and_sky")
        col = layout.column(align=True)
        col.enabled = s.sun_and_sky
        control(col, "sky_light", "Sky")
        day = col.column(align=True)
        day.enabled = lighting.has_day(ctl)
        control(day, "sun_and_moon", "Sun and Moon")
        control(day, "sun_tilt", "Sun Tilt")
        time = ctl["time"] if ctl else s.time
        day.separator()
        day.label(text=f"Time of Day: {sky.clock(time)}", icon="LIGHT_SUN" if sky.height(time) > 0 else "SOLO_ON")
        control(day, "time", "Ticks")
        row = day.row(align=True)
        for name, ticks in sky.TIMES[:4]:
            row.operator("mcb.time", text=name).ticks = ticks
        if ctl and lighting.is_animated(ctl):
            day.operator("mcb.day_stop", icon="X")
        else:
            day.operator("mcb.day_play", icon="PLAY")


CLASSES = (MCB_UL_packs, MCB_PT_main, MCB_PT_area, MCB_PT_light, MCB_PT_contents, MCB_PT_sources)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
