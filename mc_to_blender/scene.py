"""Creates Blender meshes and materials from mesher output."""
import math
import os
import tempfile
import zlib

import bpy
import numpy as np
from mathutils import Vector

from .core.looks import glow_strength, missing_colour


def load_image(tex, data):
    image = bpy.data.images.get(tex)
    if image and image.get("mc_crc") == str(zlib.crc32(data)):
        return image
    fd, path = tempfile.mkstemp(suffix=".png")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        image = bpy.data.images.load(path)
        image.name = tex
        image.pack()    # keeps the .blend self-contained
    finally:
        os.unlink(path)
    image.filepath_raw = "//" + tex.replace(":", "/") + ".png"
    image["mc_crc"] = str(zlib.crc32(data))
    image.alpha_mode = "CHANNEL_PACKED"
    return image


def build_material(tex, texture, tinted, model_glow, group=None, lights="off", flat=False):
    """One material per texture, so it is easy to find and restyle. `group`: from lighting.light_group().

    `flat`: plants, which the game lights like the ground below them. Upright faces would be too dark at noon.
    """
    mat = bpy.data.materials.new(tex)
    mat["mc_texture"] = tex
    if not mat.node_tree:       # node trees are always on from Blender 5 on
        mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    output.location = 300, 0
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.9
    bsdf.inputs["Specular IOR Level"].default_value = 0.2
    links.new(bsdf.outputs[0], output.inputs["Surface"])
    if texture.missing:
        colour = (*missing_colour(tex), 1)
        bsdf.inputs["Base Color"].default_value = colour
        mat.diffuse_color = colour
        return mat
    image = nodes.new("ShaderNodeTexImage")
    image.image = load_image(tex, texture.data)
    image.interpolation = "Closest"
    image.location = -700, 0
    colour = image.outputs["Color"]
    if tinted:
        attr = nodes.new("ShaderNodeVertexColor")
        attr.layer_name = "Tint"
        attr.location = -700, -300
        mix = nodes.new("ShaderNodeMix")
        mix.data_type, mix.blend_type = "RGBA", "MULTIPLY"
        mix.inputs[0].default_value = 1
        mix.location = -350, 0
        links.new(colour, mix.inputs[6])
        links.new(attr.outputs["Color"], mix.inputs[7])
        colour = mix.outputs[2]
    links.new(colour, bsdf.inputs["Base Color"])
    if texture.alpha != "opaque":
        links.new(image.outputs["Alpha"], bsdf.inputs["Alpha"])
    mat.surface_render_method = "BLENDED" if texture.alpha == "blend" else "DITHERED"
    if "water" in tex:
        bsdf.inputs["Roughness"].default_value = 0.08
        bsdf.inputs["Specular IOR Level"].default_value = 0.5
    strength = glow_strength(tex, model_glow)
    if flat and not strength and lights != "painted":
        light_from_above(mat, colour, image.outputs["Alpha"] if texture.alpha != "opaque" else None, bsdf, output)
    if group and (strength or lights == "painted"):
        light = nodes.new("ShaderNodeGroup")
        light.node_tree, light.location = group, (-300, -350)
        links.new(colour, light.inputs["Color"])
        light.inputs["Glow"].default_value = strength if lights == "off" else strength * 0.3
        light.inputs["Lamps"].default_value = lights == "lamps"
        light.inputs["Painted"].default_value = lights == "painted"
        links.new(light.outputs["Emission"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = 1
        if lights == "lamps":
            through = nodes.new("ShaderNodeMath")
            through.operation, through.location = "MULTIPLY", (-150, -150)
            links.new(light.outputs["Alpha"], through.inputs[0])
            through.inputs[1].default_value = 1
            if texture.alpha != "opaque":
                links.new(image.outputs["Alpha"], through.inputs[1])
            links.new(through.outputs[0], bsdf.inputs["Alpha"])
        if lights == "lamps" and strength and texture.alpha == "opaque":
            # Lava and glowstone are lit by their own glow. Their lamp right next to them would only wash them out.
            dim = nodes.new("ShaderNodeVectorMath")
            dim.operation, dim.location = "SCALE", (-150, 150)
            dim.inputs[3].default_value = 0.2
            links.new(colour, dim.inputs[0])
            links.new(dim.outputs[0], bsdf.inputs["Base Color"])
        if lights != "off":
            mat.cycles.emission_sampling = "NONE"       # the light itself comes from the lamps or the paint
    elif strength:
        links.new(colour, bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = strength
    return mat


def light_from_above(mat, colour, alpha, bsdf, output):
    """Light a material like the ground, whichever way its faces stand. Needs a way of its own in Cycles."""
    nodes, links = mat.node_tree.nodes, mat.node_tree.links

    def add(kind, x, y):
        node = nodes.new("ShaderNode" + kind)
        node.location = x, y
        return node
    up, down = add("CombineXYZ", -300, -600), add("CombineXYZ", -300, -750)
    up.inputs[2].default_value, down.inputs[2].default_value = 1, -1
    links.new(up.outputs[0], bsdf.inputs["Normal"])
    output.target = "EEVEE"
    # Cycles has no light from behind on such a face, unless it shines through. This way it does from both sides.
    through, clear, mix, cycles = (add("BsdfTranslucent", 0, -700), add("BsdfTransparent", 0, -600),
                                   add("MixShader", 200, -600), add("OutputMaterial", 400, -600))
    cycles.target = "CYCLES"
    mat.cycles.use_bump_map_correction = False      # it darkens faces whose normal is turned this far
    links.new(colour, through.inputs["Color"])
    links.new(down.outputs[0], through.inputs["Normal"])
    mix.inputs[0].default_value = 1
    if alpha:
        links.new(alpha, mix.inputs[0])
    links.new(clear.outputs[0], mix.inputs[1])
    links.new(through.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], cycles.inputs["Surface"])


def build_object(name, mesh, materials, collection, place=(0, 0, 0)):
    """`materials`: list indexed by mesh.mats. `place`: where the object stands in Blender."""
    n = len(mesh.mats)
    # Minecraft: X east, Y up, Z south. Blender: X east, Y north, Z up.
    co = mesh.verts.reshape(-1, 3)[:, (0, 2, 1)] * np.array((1, -1, 1), np.float32)
    used, slots = np.unique(mesh.mats, return_inverse=True)
    me = bpy.data.meshes.new(name)
    me.vertices.add(n * 4)
    me.vertices.foreach_set("co", co.ravel())
    me.loops.add(n * 4)
    me.loops.foreach_set("vertex_index", np.arange(n * 4, dtype=np.int32))
    me.polygons.add(n)
    me.polygons.foreach_set("loop_start", np.arange(0, n * 4, 4, dtype=np.int32))
    for i in used:
        me.materials.append(materials[i])
    me.polygons.foreach_set("material_index", slots.reshape(-1).astype(np.int32))
    uv = me.uv_layers.new(name="UVMap")
    uv.data.foreach_set("uv", mesh.uvs.ravel())
    rgba = np.ones((n * 4, 4), np.float32)
    rgba[:, :3] = np.repeat(mesh.tints, 4, axis=0)
    tint = me.color_attributes.new("Tint", "BYTE_COLOR", "CORNER")
    tint.data.foreach_set("color_srgb", rgba.ravel())
    if mesh.light is not None:
        # For shaders. Red: light from blocks, green: from the sky, blue: given off by the block itself; 1 is level 15.
        levels = np.ones((n * 4, 4), np.float32)
        levels[:, :3] = mesh.light.reshape(-1, 3) / 15
        me.color_attributes.new("mc_light", "BYTE_COLOR", "CORNER").data.foreach_set("color", levels.ravel())
        me.attributes.new("mc_kind", "INT", "FACE").data.foreach_set("value", mesh.kinds.astype(np.int32))
        me.color_attributes.active_color = me.color_attributes["Tint"]
    me.update(calc_edges=True)
    me.validate()
    obj = bpy.data.objects.new(name, me)
    obj.location = place
    collection.objects.link(obj)
    return obj


def _footprint(objects):
    corners = np.array([o.matrix_world @ Vector(c) for o in objects for c in o.bound_box])
    return corners.min(axis=0)[:2], corners.max(axis=0)[:2]


def hide_older(scene, new, objects, name):
    """Hide earlier imports that stand in the same place, so that two models don't fill the same space.

    Nothing is deleted: the eye in the outliner brings them back. Returns how many were hidden.
    """
    low, high = _footprint(objects)
    hidden = 0
    for old in scene.collection.children_recursive:
        if old == new or old.hide_viewport or "mc_origin" not in old or old.get("mc_lamps"):
            continue
        # Imports from before 0.7 know only their name.
        if old.get("mc_world", new["mc_world"]) != new["mc_world"] or old.name.split(".")[0] != name.split(".")[0] \
                or old.get("mc_dimension", new["mc_dimension"]) != new["mc_dimension"]:
            continue
        there = [o for o in old.objects if o.type == "MESH"]
        if not there:
            continue
        a, b = _footprint(there)
        shared = np.prod(np.maximum(0, np.minimum(b, high) - np.maximum(a, low)))
        if shared >= 0.9 * min(np.prod(b - a), np.prod(high - low)):
            old.hide_viewport = old.hide_render = True
            hidden += 1
    return hidden


def show(context, objects, lit=False):
    """Turn one 3D view to the objects and show their textures. The scene's camera and other views stay as they are.

    `lit`: show the lights and the sky of the scene as well, which Blender's material preview leaves out at first.
    """
    views = [a for a in context.screen.areas if a.type == "VIEW_3D"] if context.screen else []
    if not views or not objects:
        return
    area = context.area if context.area in views else max(views, key=lambda a: a.width * a.height)
    space = area.spaces.active
    region = next(r for r in area.regions if r.type == "WINDOW")
    corners = np.array([o.matrix_world @ Vector(c) for o in objects for c in o.bound_box])
    low, high = corners.min(axis=0), corners.max(axis=0)
    radius = max(1.0, float(np.linalg.norm(high - low)) / 2)
    # The longer side of a view sees 72 mm at the distance of its focal length.
    half = 36 / space.lens * min(region.width, region.height) / max(region.width, region.height, 1)
    distance = radius / math.sin(math.atan(half))
    view = space.region_3d
    if view.view_perspective == "CAMERA":
        view.view_perspective = "PERSP"
    view.view_location = (low + high) / 2
    view.view_distance = distance
    space.clip_end = max(space.clip_end, 3 * (distance + radius))
    if space.shading.type in {"WIREFRAME", "SOLID"}:
        space.shading.type = "MATERIAL"
    if lit and space.shading.type == "MATERIAL":
        space.shading.use_scene_lights = space.shading.use_scene_world = True
    area.tag_redraw()
