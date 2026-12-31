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


class MCB_PT_main(Panel, bpy.types.Panel):
    bl_label = "Import World"

    def draw(self, context):
        s = context.scene.mcb
        layout = self.layout
        self.draw_map(context, layout)
        row = layout.row(align=True)
        row.prop(s, "world_pick", text="")
        row.operator("mcb.folder_add", text="", icon="ADD")
        row.operator("mcb.refresh", text="", icon="FILE_REFRESH")
        layout.prop(s, "world_path", text="")
        if s.error:
            layout.label(text=s.error, icon="ERROR")
            return
        if not s.info:
            return
        layout.label(text=s.info, icon="WORLD")
        layout.use_property_split = True
        layout.prop(s, "dimension")
        col = layout.column(align=True)
        col.prop(s, "center_x", text="Centre X")
        col.prop(s, "center_z", text="Z")
        col = layout.column(align=True)
        col.prop(s, "size")
        col.prop(s, "length")
        col = layout.column(align=True)
        col.prop(s, "y_min")
        col.prop(s, "y_max", text="To")
        col = layout.column(align=True)
        for name in ("fluids", "small", "split"):
            col.prop(s, name)
        layout.prop(s, "origin")
        row = layout.row()
        row.scale_y = 1.5
        row.operator("mcb.import_world", icon="IMPORT")
        layout.operator("mcb.export_obj", icon="EXPORT")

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
        layout.separator()


class MCB_PT_sources(Panel, bpy.types.Panel):
    bl_label = "Mods and Resource Packs"
    bl_parent_id = "MCB_PT_main"

    @classmethod
    def poll(cls, context):
        return bool(context.scene.mcb.info)

    def draw(self, context):
        s = context.scene.mcb
        layout = self.layout
        layout.prop(s, "game_dir")
        layout.prop(s, "jar")
        if s.jar and s.version and s.version not in s.jar:
            layout.label(text=f"Not the jar for {s.version}", icon="INFO")
        layout.prop(s, "use_mods")
        left_out = len(ops.skipped_mods(s))
        if s.use_mods and left_out:
            layout.label(text=f"{left_out} mod{'s' * (left_out > 1)} left out (chosen on the map)", icon="INFO")
        layout.label(text="Resource packs (last one wins)")
        row = layout.row()
        row.template_list("MCB_UL_packs", "", s, "packs", s, "pack_index", rows=3)
        col = row.column(align=True)
        col.operator("mcb.pack_add", text="", icon="ADD")
        col.operator("mcb.pack_move", text="", icon="TRIA_UP").up = True
        col.operator("mcb.pack_move", text="", icon="TRIA_DOWN").up = False


class MCB_PT_light(Panel, bpy.types.Panel):
    bl_label = "Light and Sky"
    bl_parent_id = "MCB_PT_main"

    @classmethod
    def poll(cls, context):
        return bool(context.scene.mcb.info or lighting.control(context.scene))

    def draw(self, context):
        s, layout = context.scene.mcb, self.layout
        layout.use_property_split = True
        if s.info and not s.error:
            col = layout.column(heading="Next Import")
            col.prop(s, "sky")
            col = layout.column()
            col.prop(s, "lights")
            if s.lights == "lamps":
                col.prop(s, "max_lights")
        ctl = lighting.control(context.scene)
        if not ctl:
            return
        layout.separator()
        if ctl.get("mc_in_use") and ctl.get("mc_kind") == "overworld":
            self.draw_day(layout, ctl)
        col = layout.column(align=True)
        col.prop(ctl, '["block_light"]', text="Block Light", slider=True)
        if ctl.get("mc_in_use"):
            if ctl.get("mc_kind") == "overworld":
                col.prop(ctl, '["sun_and_moon"]', text="Sun and Moon", slider=True)
            col.prop(ctl, '["sky_light"]', text="Sky Light", slider=True)
            if ctl.get("mc_kind") == "overworld":
                col.prop(ctl, '["sun_tilt"]', text="Sun Tilt", slider=True)
            layout.operator("mcb.sky_remove", icon="X")
        elif ctl.get("mc_world"):
            layout.label(text="This scene has its own sky", icon="INFO")
            layout.operator("mcb.sky_use", icon="LIGHT_SUN")

    @staticmethod
    def draw_day(layout, ctl):
        col = layout.column(align=True)
        col.label(text=f"Time of day: {sky.clock(ctl['time'])}", icon="LIGHT_SUN" if sky.height(ctl["time"]) > 0 else "SOLO_ON")
        col.prop(ctl, '["time"]', text="Ticks", slider=True)
        row = col.row(align=True)
        for name, ticks in sky.TIMES[:4]:
            row.operator("mcb.time", text=name).ticks = ticks
        if lighting.is_animated(ctl):
            layout.operator("mcb.day_stop", icon="X")
        else:
            layout.operator("mcb.day_play", icon="PLAY")


CLASSES = (MCB_UL_packs, MCB_PT_main, MCB_PT_light, MCB_PT_sources)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
