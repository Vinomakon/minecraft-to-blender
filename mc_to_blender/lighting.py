"""Minecraft's light in Blender: lamps for glowing blocks, and a sky with sun, moon and stars.

One empty, "Minecraft Light", carries the controls as custom properties. Everything else follows them through
drivers, so they can be animated, and a saved .blend works without this add-on.

Every import prepares lamps and sky, but leaves them hidden. switch() shows or hides them, which needs no new import
and no new shaders. What is hidden costs nothing while the view moves.
"""
import math
import os

import bpy
import numpy as np

from .core import sky
from .core.light import power

CONTROL, SUN, MOON, WORLD, GROUP = "Minecraft Light", "Minecraft Sun", "Minecraft Moon", "Minecraft Sky", "Minecraft Light"
CONTROLS = {    # name -> (start value, lowest, highest on the slider, about)
    "time": (6000.0, 0, 24000, "Time in ticks: 0 is 6:00, 6000 noon, 18000 midnight. It may go on past 24000"),
    "block_light": (1.0, 0, 4, "Strength of torches, lava and other light from blocks"),
    "sun_and_moon": (1.0, 0, 4, "Strength of sun and moon"),
    "sky_light": (1.0, 0, 4, "Strength of the light from the sky. Raise it for brighter nights"),
    "sun_tilt": (0.0, -60, 60, "Leans the path of the sun to the south, in degrees. The game has 0"),
}
GROUP_VERSION = 2
FRACTION = "fmod(t, 24000)"


# -- the controls ----------------------------------------------------------------------------------------


def control(scene):
    """The empty with the controls in this scene, or None."""
    return next((o for o in scene.objects if o.get("mc_control")), None)


def make_control(scene, start=None):
    """`start`: {name: value} to begin with instead of the usual values."""
    ctl = control(scene)
    if ctl:
        return ctl
    coll = bpy.data.collections.new("Minecraft Sky")
    scene.collection.children.link(coll)
    coll["mc_sky"] = True
    ctl = bpy.data.objects.new(CONTROL, None)
    ctl.empty_display_size = 2
    ctl["mc_control"] = True
    coll.objects.link(ctl)
    for name, (value, low, high, about) in CONTROLS.items():
        ctl[name] = float((start or {}).get(name, value))
        ctl.id_properties_ui(name).update(min=low, max=1e7 if name == "time" else high, soft_min=low, soft_max=high,
                                          description=about, default=value, precision=0 if name == "time" else 2)
    return ctl


def drive(owner, path, ctl, prop, expression="v", index=-1, curve=None, also=None):
    """Let a value follow a control, if given through a curve [(x, y), ...]."""
    owner.driver_remove(path, index)        # `also`: an object whose "daylight" is used in the expression as d
    f = owner.driver_add(path, index)
    f.driver.type = "SCRIPTED"
    for name, target, source in (("t", ctl, "time"), ("v", ctl, prop), ("d", also, "daylight")):
        if not target or name not in expression.replace("radians", ""):
            continue
        var = f.driver.variables.new()
        var.name = name
        var.targets[0].id = target
        var.targets[0].data_path = f'["{source}"]'
    f.driver.expression = expression
    for m in list(f.modifiers):
        f.modifiers.remove(m)
    f.keyframe_points.clear()
    for x, y in curve or ():
        f.keyframe_points.insert(x, y, options={"FAST"}).interpolation = "LINEAR"
    f.update()


# -- light from blocks ------------------------------------------------------------------------------------------


def _node(tree, kind, x, y, **inputs):
    n = tree.nodes.new("ShaderNode" + kind)
    n.location = x, y
    for key, value in inputs.items():
        n.inputs[int(key[1:])].default_value = value
    return n


def _math(tree, operation, x, y, a, b=None, c=None, clamp=False):
    n = _node(tree, "Math", x, y)
    n.operation, n.use_clamp = operation, clamp
    for i, v in enumerate((a, b, c)):
        if v is None:
            continue
        if isinstance(v, (int, float)):
            n.inputs[i].default_value = v
        else:
            tree.links.new(v, n.inputs[i])
    return n.outputs[0]


def _vector(tree, operation, x, y, a, b=None, scale=None):
    n = _node(tree, "VectorMath", x, y)
    n.operation = operation
    for i, v in ((0, a), (1, b), (3, scale)):
        if v is None:
            continue
        if isinstance(v, (int, float, tuple)):
            n.inputs[i].default_value = v
        else:
            tree.links.new(v, n.inputs[i])
    return n


def light_group():
    """The node group in every material: what a face gives off. Shaders can replace it in one place.

    The values "On", "Lamps", "Paint" and "Glow" in it say which light is on, for all materials at once: see switch().
    """
    tree = next((g for g in bpy.data.node_groups if g.get("mc_light") == GROUP_VERSION), None)
    if tree:
        return tree
    tree = bpy.data.node_groups.new(GROUP, "ShaderNodeTree")
    tree["mc_light"] = GROUP_VERSION
    for name, kind, value in (("Color", "NodeSocketColor", (1, 1, 1, 1)), ("Glow", "NodeSocketFloat", 0)):
        tree.interface.new_socket(name, in_out="INPUT", socket_type=kind).default_value = value
    for name, kind in (("Emission", "NodeSocketColor"), ("Alpha", "NodeSocketFloat"), ("Base", "NodeSocketColor")):
        tree.interface.new_socket(name, in_out="OUTPUT", socket_type=kind)
    start, end = tree.nodes.new("NodeGroupInput"), tree.nodes.new("NodeGroupOutput")
    start.location, end.location = (-900, 0), (700, 0)
    on, lamps, paint, share = (_node(tree, "Value", -900, -450 - 120 * i) for i in range(4))
    for n, name, value in ((on, "On", 0), (lamps, "Lamps", 0), (paint, "Paint", 0), (share, "Glow", 1)):
        n.name = n.label = name
        n.outputs[0].default_value = value
    attr = _node(tree, "Attribute", -900, -300)
    attr.attribute_name = "mc_light"
    level = _node(tree, "SeparateColor", -700, -300)
    tree.links.new(attr.outputs["Color"], level.inputs[0])
    path = _node(tree, "LightPath", -900, 400)
    # The game's own curve from light level to brightness: x / (4 - 3x)
    x = level.outputs[0]
    bright = _math(tree, "DIVIDE", -300, -300, x, _math(tree, "MULTIPLY_ADD", -500, -350, x, -3.0, 4.0))
    warm = _vector(tree, "SCALE", 220, -300, (1.0, 0.68, 0.4), scale=_math(tree, "MULTIPLY", 0, -300, bright, paint.outputs[0]))
    glow = _math(tree, "MULTIPLY", -100, 0, start.outputs["Glow"], share.outputs[0])
    both = _vector(tree, "ADD", 380, -150, warm.outputs[0], glow)
    # Lamps already carry the light of glowing faces: hitting them by chance as well would only add noise.
    seen = _math(tree, "MULTIPLY_ADD", -300, 250, _math(tree, "MULTIPLY", -400, 300, on.outputs[0],
                 path.outputs["Is Diffuse Ray"]), -1.0, 1.0)
    both = _vector(tree, "SCALE", 460, 0, both.outputs[0], scale=seen)
    out = _vector(tree, "MULTIPLY", 560, 0, both.outputs[0], start.outputs["Color"])
    tree.links.new(out.outputs[0], end.inputs["Emission"])
    # A lamp stands inside its block, whose own faces must not hold it back.
    through = _math(tree, "MULTIPLY", -300, 450, lamps.outputs[0], path.outputs["Is Shadow Ray"])
    tree.links.new(_math(tree, "SUBTRACT", -100, 450, 1.0, through), end.inputs["Alpha"])
    # Lava and glowstone are lit by their own glow. Their lamp right next to them would only wash them out.
    dim = _vector(tree, "SCALE", 560, 250, start.outputs["Color"],
                  scale=_math(tree, "MULTIPLY_ADD", 380, 250, lamps.outputs[0], -0.8, 1.0))
    tree.links.new(dim.outputs[0], end.inputs["Base"])
    return tree


def forget_lamps(scene, world, dimension, bounds):
    """Take away older lamps where new ones of the same place are about to come, for areas that partly overlap."""
    x0, y0, z0, x1, y1, z1 = bounds
    hidden = {c for p in scene.collection.children_recursive if p.hide_viewport for c in p.children}
    for coll in [c for c in scene.collection.children_recursive if c.get("mc_lamps") and c not in hidden]:
        if (coll.get("mc_world"), coll.get("mc_dimension")) != (world, dimension):
            continue
        ox, _, oz = coll["mc_origin"]
        for points in [o for o in coll.objects if o.type == "MESH"]:
            me = points.data
            co = np.empty(len(me.vertices) * 3, np.float32)
            me.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)
            x, y, z = co[:, 0] + ox, co[:, 2], oz - co[:, 1]
            keep = ~((x >= x0) & (x < x1) & (z >= z0) & (z < z1))
            if keep.all():
                continue
            lamp = points.children[0].data if points.children else None
            if keep.any():
                me.clear_geometry()
                me.vertices.add(int(keep.sum()))
                me.vertices.foreach_set("co", co[keep].ravel())
                me.update()
                continue
            for o in (*points.children, points):
                bpy.data.objects.remove(o)
            bpy.data.meshes.remove(me)
            if lamp and not lamp.users:
                bpy.data.lights.remove(lamp)
        if not coll.objects:
            bpy.data.collections.remove(coll)


def add_lamps(ctl, collection, lamps, place, tags):
    """`lamps`: from Mesher.lamps(). One lamp per kind and brightness, repeated at every point of a small mesh.

    There are two sets, hidden until switch(). Shadows of hundreds of lamps are far too slow for turning the view, so
    the view normally shows lamps without them, and renders use the ones with shadows.
    """
    coll = bpy.data.collections.new(collection.name + " lights")
    collection.children.link(coll)
    coll["mc_lamps"] = True
    for key, value in tags.items():
        coll[key] = value
    number = 0
    for name, level, colour, size, spots, count in lamps:
        # Lamps that stand for a similar number of blocks share their strength.
        step = np.ceil(np.log2(count)).astype(int)
        for s in np.unique(step):
            at = spots[step == s].astype(np.float32)[:, (0, 2, 1)] * np.array((1, -1, 1), np.float32)
            title = f"{name} light" + (f" x{2 ** s}" if s else "")
            for shadows in (False, True):
                label = title if shadows else title + " (view)"
                me = bpy.data.meshes.new(label)
                me.vertices.add(len(at))
                me.vertices.foreach_set("co", at.ravel())
                me.update()
                points = bpy.data.objects.new(label, me)
                points.location = place
                points.instance_type = "VERTS"
                points.show_instancer_for_render = False
                lamp = bpy.data.lights.new(label, "POINT")
                lamp.color = colour
                lamp.shadow_soft_size = (0.12 if level > 7 else 0.35) if s == 0 else 0.5      # weak ones glow softly
                lamp.use_custom_distance = True         # EEVEE is faster if it knows where a light ends
                lamp.cutoff_distance = 2 * level + (size if s else 0)
                # Without this, shadows as fine as a pixel fill up EEVEE's memory after a few lamps.
                lamp.shadow_maximum_resolution = 0.2
                lamp.use_shadow = shadows
                lamp["mc_level"] = level
                watts = power(level, 2.0 ** s)
                lamp.energy = watts
                drive(lamp, "energy", ctl, "block_light", f"{watts:.2f} * v")
                source = bpy.data.objects.new(label + " source", lamp)
                source.parent = points
                for o in (points, source):
                    coll.objects.link(o)
                    o["mc_shadows"] = shadows
                    o.hide_viewport = o.hide_render = True
            number += len(at)
    return number


# -- the sky ------------------------------------------------------------------------------------------------------------


def _ramp(tree, x, y, fraction, stops):
    """Colours over the day. `stops`: [(tick, linear r, g, b, a)], at most 32."""
    n = _node(tree, "ValToRGB", x, y)
    tree.links.new(fraction, n.inputs[0])
    e = n.color_ramp.elements
    while len(e) > 1:
        e.remove(e[-1])
    for i, (tick, *rgba) in enumerate(stops):
        stop = e[0] if i == 0 else e.new(tick / sky.DAY)
        stop.position, stop.color = tick / sky.DAY, rgba
    return n


# Close together where the sky changes quickly
STOPS = (0, 133, 400, 730, 1200, 6000, 10800, 11270, 11600, 11867, 12200, 12500, 12800, 13140, 13400, 13670, 14100, 18000,
         21900, 22330, 22600, 22860, 23200, 23500, 23800, 23999)


def day_colours(base_sky, base_fog):
    """Linear colours for STOPS: overhead, horizon, light from the sky."""
    out = {"zenith": [], "horizon": [], "ambient": []}
    for t in STOPS:
        zenith = sky.linear(b * f for b, f in zip(base_sky, sky.at("sky", t)))
        fog = sky.linear(b * f for b, f in zip(base_fog, sky.at("fog", t)))
        # The game lights blocks by `light` x `strength`. A part of it is the sky's own colour, for softer shadows.
        light, strength = sky.linear(sky.at("light", t)), sky.at("strength", t)
        tone = [0.65 + 0.35 * c for c in sky.linear(base_sky)]
        ambient = [0.75 * a * b * strength ** 0.7 for a, b in zip(light, tone)]     # nights stay readable
        out["zenith"].append((t, *zenith, 1))
        out["horizon"].append((t, *fog, 1))
        out["ambient"].append((t, *ambient, 1))
    return out


def _picture(tree, x, y, picture, name, u, v, load):
    """Colour of the sun or moon picture where it is in the sky, black elsewhere."""
    data, (px, py, pw, ph) = picture
    at = _node(tree, "CombineXYZ", x, y)
    inside = 1.0
    for i, (c, start, share) in enumerate(((u, px, pw), (v, py, ph))):
        tree.links.new(_math(tree, "MULTIPLY_ADD", x - 200, y - 100 * i, c, share, start), at.inputs[i])
        inside = _math(tree, "MULTIPLY", x + 200, y - 200 - 100 * i, inside,
                       _math(tree, "COMPARE", x, y - 200 - 100 * i, c, 0.5, 0.5))
    if not data:
        return _vector(tree, "SCALE", x + 400, y, (1.0, 0.95, 0.7), scale=inside).outputs[0]
    image = _node(tree, "TexImage", x + 200, y)
    image.image, image.interpolation, image.extension = load(name, data), "Closest", "EXTEND"
    tree.links.new(at.outputs[0], image.inputs[0])
    lit = _vector(tree, "SCALE", x + 500, y, image.outputs[0], scale=image.outputs[1])
    return _vector(tree, "SCALE", x + 650, y, lit.outputs[0], scale=inside).outputs[0]


def build_world(ctl, kind, base_sky, base_fog, ambient, sun, moon, load):
    """A world that shows Minecraft's sky and lights the scene. Uses the add-on's own world again if there is one."""
    world = next((w for w in bpy.data.worlds if w.get("mc_sky") and w.get("mc_control") == ctl), None)
    if not world:
        world = bpy.data.worlds.new(WORLD)
        world["mc_sky"], world["mc_control"] = True, ctl
    no_hidden_suns(world)
    if not world.node_tree:
        world.use_nodes = True
    tree = world.node_tree
    if tree.animation_data:
        for f in list(tree.animation_data.drivers):
            tree.animation_data.drivers.remove(f)
    tree.nodes.clear()
    link = tree.links.new
    out = _node(tree, "OutputWorld", 2400, 0)
    seen, lights = _node(tree, "Background", 1900, 200), _node(tree, "Background", 1900, -100)
    mix, path = _node(tree, "MixShader", 2150, 0), _node(tree, "LightPath", 1650, 500)
    # What the camera and mirrors see has a small bright sun; what lights the scene is smooth, so it stays free of noise.
    link(path.outputs["Is Diffuse Ray"], mix.inputs[0])
    link(seen.outputs[0], mix.inputs[1])
    link(lights.outputs[0], mix.inputs[2])
    link(mix.outputs[0], out.inputs[0])
    lights.name = "Sky Light"
    drive(lights.inputs[1], "default_value", ctl, "sky_light")
    if kind != "overworld":
        seen.inputs[0].default_value = (*sky.linear(base_fog), 1)
        # These dimensions have no day. Their ambient light is far darker than their look on screen in the game.
        lights.inputs[0].default_value = (*(4 * c for c in sky.linear(ambient)), 1)
        return world

    def value(name, expression, prop="time", curve=None):
        n = _node(tree, "Value", -1600, -200 * len([x for x in tree.nodes if x.type == "VALUE"]))
        n.name = n.label = name
        drive(n.outputs[0], "default_value", ctl, prop, expression, curve=curve)
        return n.outputs[0]
    day = value("Time of Day", "fmod(t, 24000) / 24000")
    turn = value("Sun Angle", FRACTION, curve=sun_curve())
    tilt = value("Sun Tilt", "-radians(v)", "sun_tilt")
    stars = value("Stars", FRACTION, curve=[(t, sky.at("stars", t)) for t in (0, *(k for k, _ in sky.TRACKS["stars"]), 24000)])
    colours = day_colours(base_sky, base_fog)
    zenith, horizon, light = (_ramp(tree, 0, 600 - 300 * i, day, colours[k]).outputs[0]
                              for i, k in enumerate(("zenith", "horizon", "ambient")))
    link(light, lights.inputs[0])
    glow = _ramp(tree, 0, -400, day, [(t, *sky.linear(c[:3]), c[3]) for t, c in sky.TRACKS["glow"]])

    # Direction of view, and the same turned with the sun: there the sun is at +Z and the moon at -Z.
    view = _node(tree, "TexCoord", -1600, 400).outputs["Generated"]
    split = _node(tree, "SeparateXYZ", -600, 300)
    link(view, split.inputs[0])
    turned = view
    for axis, angle in (("X_AXIS", tilt), ("Y_AXIS", turn)):
        n = _node(tree, "VectorRotate", -1000 if axis == "X_AXIS" else -800, -200)
        n.rotation_type = axis
        link(turned, n.inputs[0])
        link(angle, n.inputs[3])
        turned = n.outputs[0]
    own = _node(tree, "SeparateXYZ", -600, -200)
    link(turned, own.inputs[0])
    x, y, z = own.outputs

    # Horizon to zenith, with the glow of sunrise and sunset low above the side where the sun is
    up = _math(tree, "SMOOTH_MIN", -300, 350, _math(tree, "MULTIPLY", -450, 350, split.outputs[2], 2.6), 1.0, 0.3, clamp=True)
    base = _node(tree, "Mix", 400, 500)
    base.data_type = "RGBA"
    link(up, base.inputs[0])
    link(horizon, base.inputs[6])
    link(zenith, base.inputs[7])
    side = value("Sun Side", FRACTION, curve=[(0, 1), (5999, 1), (6001, -1), (17999, -1), (18001, 1), (24000, 1)])
    facing = _math(tree, "MULTIPLY_ADD", -300, 0, _math(tree, "MULTIPLY", -450, 0, split.outputs[0], side), 0.75, 0.25, clamp=True)
    low = _math(tree, "SUBTRACT", -300, 150, 1.0, _math(tree, "MULTIPLY", -450, 150, _math(tree, "ABSOLUTE", -550, 150,
                split.outputs[2]), 2.8), clamp=True)
    amount = _math(tree, "MULTIPLY", 100, 0, _math(tree, "MULTIPLY", -100, 50, facing, low), glow.outputs[1])
    dusk = _node(tree, "Mix", 700, 300)
    dusk.data_type = "RGBA"
    link(amount, dusk.inputs[0])
    link(base.outputs[2], dusk.inputs[6])
    link(glow.outputs[0], dusk.inputs[7])

    # Sun and moon: 30 and 20 blocks wide, 100 blocks away
    above = _math(tree, "GREATER_THAN", 300, -900, split.outputs[2], -0.02)
    parts = []
    for i, (picture, name, wide, sign) in enumerate(((sun, "sun", 0.3, 1.0), (moon, "moon", 0.2, -1.0))):
        away = _math(tree, "MULTIPLY", -400, -600 - 500 * i, z, sign)
        size = _math(tree, "MULTIPLY", -250, -600 - 500 * i, _math(tree, "MAXIMUM", -320, -600 - 500 * i, away, 0.05), 2 * wide)
        u, v = (_math(tree, "MULTIPLY_ADD", 0, -600 - 500 * i - 100 * j, _math(tree, "DIVIDE", -100, -600 - 500 * i - 100 * j,
                c, size), 1.0, 0.5) for j, c in enumerate((x, y)))
        spot = _picture(tree, 500, -600 - 500 * i, picture, name, u, v, load)
        parts.append(_vector(tree, "SCALE", 1200, -600 - 500 * i, spot, scale=(3.0, 1.2)[i]).outputs[0])

    # Stars: at most one small square in each cell of a grid around the world
    cells = _node(tree, "TexVoronoi", -100, -1700)
    cells.inputs["Scale"].default_value = 30
    cells.inputs["Randomness"].default_value = 0.9
    cells.distance = "CHEBYCHEV"
    link(turned, cells.inputs["Vector"])
    pick = _node(tree, "SeparateColor", 100, -1800)
    link(cells.outputs["Color"], pick.inputs[0])
    dot = _math(tree, "LESS_THAN", 100, -1650, cells.outputs["Distance"], _math(tree, "MULTIPLY", -50, -1950, pick.outputs[1], 0.07))
    dot = _math(tree, "MULTIPLY", 250, -1750, dot, _math(tree, "GREATER_THAN", 100, -1950, z, -0.985))     # not over the moon
    dot = _math(tree, "MULTIPLY", 300, -1700, _math(tree, "MULTIPLY", 200, -1700, dot, pick.outputs[2]), stars)
    parts.append(_vector(tree, "SCALE", 1200, -1600, (2.0, 2.0, 2.0), scale=dot).outputs[0])
    total = _vector(tree, "ADD", 1350, -700, _vector(tree, "ADD", 1300, -600, parts[0], parts[1]).outputs[0], parts[2])
    total = _vector(tree, "SCALE", 1450, -500, total.outputs[0], scale=above)
    link(_vector(tree, "ADD", 1650, 200, dusk.outputs[2], total.outputs[0]).outputs[0], seen.inputs[0])
    return world


def sun_curve():
    """(tick, radians) through a day without a jump, so that nothing spins back at noon."""
    out = []
    for t in range(0, sky.DAY + 1, 500):
        a = sky.sun_angle(t) if t < sky.DAY else sky.sun_angle(0)
        out.append((t, math.radians(a - 360 if t < sky.NOON and a else a)))
    # From noon to midnight and on: 0 .. 360, before noon -78 .. 0
    out[-1] = out[-1][0], math.radians(sky.sun_angle(0))
    return out


def strength_at(h):
    """1 when sun or moon are high up, 0 from the horizon down."""
    return max(0.0, min(1.0, h / 0.35)) ** 0.7


def no_hidden_suns(world):
    """Stop EEVEE from adding suns of its own for very bright spots in the sky.

    Ours has no such spots. And where a scene has other suns, EEVEE (seen in 5.1) sometimes reads the strength of its
    own ones from the wrong place, and the whole view turns white until it is set up again.
    """
    if hasattr(world, "sun_threshold"):
        world.sun_threshold = 0


def no_glare(obj):
    """Keep sun and moon from mirroring in water. The picture of them in the sky still does.

    Minecraft's water is perfectly flat. Without perspective all of it is seen from the same angle, so at some times of
    day the whole surface threw the sun at the viewer at once and the view turned white.
    """
    obj.data.specular_factor = 0        # EEVEE
    obj.visible_glossy = False          # Cycles


def add_sun_and_moon(ctl):
    coll = ctl.users_collection[0]
    ticks = sorted({*range(0, sky.DAY + 1, 500), *(t for t in STOPS if t < 23999), 12700, 12786, 12900, 23100, 23215, 23300})
    for name, turn, watts in ((SUN, 0, 4.0), (MOON, math.pi, 0.9)):
        obj = next((o for o in coll.objects if o.get("mc_lamp") == name), None)
        if not obj:
            obj = bpy.data.objects.new(name, bpy.data.lights.new(name, "SUN"))
            obj["mc_lamp"] = name
            coll.objects.link(obj)
        obj.rotation_mode = "YXZ"           # around the path first, then the tilt of the path
        drive(obj, "rotation_euler", ctl, "sun_tilt", "radians(v)", 0)
        drive(obj, "rotation_euler", ctl, "time", FRACTION, 1, [(t, turn - a) for t, a in sun_curve()])
        lamp, night = obj.data, turn > 0
        lamp.angle = math.radians(1.5)
        no_glare(obj)
        lamp.shadow_maximum_resolution = 0.05       # finer ones fill up EEVEE's memory above large areas
        strength = [(t, watts * strength_at(-sky.height(t) if night else sky.height(t))) for t in ticks]
        obj["daylight"] = 1.0
        drive(obj, '["daylight"]', ctl, "time", FRACTION, curve=strength)
        drive(lamp, "energy", ctl, "sun_and_moon", "v * d", also=obj)
        for i in range(3):
            if night:
                lamp.color[i] = (0.42, 0.5, 1.0)[i]
            else:
                # White by day, the colour of the glow near the horizon
                drive(lamp, "color", ctl, "time", FRACTION, i, [(t, _sun_colour(t)[i]) for t in ticks])


def _sun_colour(tick):
    low = 1 - min(1.0, max(0.0, sky.height(tick)) / 0.5)
    return [a + (b - a) * low ** 1.5 for a, b in zip((1.0, 0.95, 0.86), (1.0, 0.42, 0.14))]


def make_sky(scene, job, load):
    """Prepare sun, moon and sky for an imported area. They stay hidden until switch()."""
    s = job.settings
    x, _, z = job.origin.tolist()
    dim = job.mesher.dim
    chunk = dim.chunk(x >> 4, z >> 4)
    biome = "minecraft:plains"
    if chunk and chunk.biomes:
        level = min(chunk.biomes, key=lambda y: abs(y - 5))
        cells = chunk.biomes[level]
        biome = job.world.biomes[cells if isinstance(cells, int) else int(cells[0])]
    kind, base_sky, base_fog, ambient = sky.surroundings(job.assets, dim.key, biome)
    ctl = make_control(scene)
    ticks = job.world.ticks()
    new = ctl.get("mc_time_of") != os.path.normpath(job.world.path)
    if not is_animated(ctl) and (new or s.time >= 0):       # a time that was set by hand stays
        ctl["time"] = float(s.time if s.time >= 0 else ticks % sky.DAY)
    ctl["mc_time_of"] = os.path.normpath(job.world.path)
    ctl["mc_kind"] = kind
    sun, moon = sky.pictures(job.assets, sky.moon_phase(ticks))
    ctl["mc_world"] = build_world(ctl, kind, base_sky, base_fog, ambient, sun, moon, load)
    add_sun_and_moon(ctl)
    ctl.update_tag()


# -- on and off -----------------------------------------------------------------------------------------------------


def has_day(ctl):
    """Nether and End have a sky, but no sun and no time of day."""
    return not ctl or ctl.get("mc_kind", "overworld") == "overworld"


def switch(scene, style="", shadows=False, sky_on=False):
    """Show or hide what the imports prepared. `style`: light from blocks, "lamps", "painted" or "" for none.

    The scene's own world comes back when the sky goes. Its own lights are never touched.
    """
    ctl = control(scene)
    if not ctl:
        return
    for coll in scene.collection.children_recursive:
        if not coll.get("mc_lamps"):
            continue
        for o in coll.objects:
            fine = o.get("mc_shadows")          # None: from version 0.7.0, which had one set for everything
            o.hide_viewport = style != "lamps" or fine is not None and fine != shadows
            o.hide_render = style != "lamps" or fine is False
    tree = next((g for g in bpy.data.node_groups if g.get("mc_light") == GROUP_VERSION), None)
    if tree:
        value = {name: tree.nodes[name].outputs[0] for name in ("On", "Lamps", "Paint", "Glow")}
        value["On"].default_value = bool(style)
        value["Lamps"].default_value = style == "lamps"
        for name, usual, used, expression in (("Paint", 0, style == "painted", "v"), ("Glow", 1, style, "0.3 * min(v, 1)")):
            value[name].driver_remove("default_value")
            value[name].default_value = usual
            if used:
                drive(value[name], "default_value", ctl, "block_light", expression)
        for mat in bpy.data.materials:
            if mat.get("mc_glow"):      # with lamps or paint, the glow itself need not light anything
                mat.cycles.emission_sampling = "NONE" if style else "AUTO"
    world = ctl.get("mc_world")
    if world:
        no_hidden_suns(world)       # also for imports from before 0.7.2
    for o in ctl.users_collection[0].objects:
        if o.get("mc_lamp"):
            no_glare(o)         # also for imports from before 0.7.2
            o.hide_viewport = o.hide_render = not (sky_on and world and has_day(ctl))
    if sky_on and world and scene.world != world:
        ctl["mc_before"] = scene.world
        scene.world = world
    elif not sky_on and world and scene.world == world:
        scene.world = ctl.get("mc_before")
    ctl.hide_viewport = not (style or sky_on)
    ctl.update_tag()


def switch_views(context, lamps, sky_on):
    """Blender's material preview leaves out lights and sky of the scene at first. Show them while ours are on."""
    for window in context.window_manager.windows:
        if window.scene != context.scene:
            continue
        for area in window.screen.areas:
            if area.type != "VIEW_3D":
                continue
            shading = area.spaces.active.shading
            if (lamps or sky_on) and area == context.area and shading.type in {"WIREFRAME", "SOLID"}:
                shading.type = "MATERIAL"
            if shading.type != "MATERIAL":
                continue
            # Remember what we turned on, so that a choice of the user is never turned off.
            key = f"mc_view_{window.screen.areas[:].index(area)}"
            ours = set(str(window.screen.get(key, "")).split())
            for name, on in (("use_scene_lights", lamps or sky_on), ("use_scene_world", sky_on)):
                if on and not getattr(shading, name):
                    setattr(shading, name, True)
                    ours.add(name)
                elif not on and name in ours:
                    setattr(shading, name, False)
                    ours.discard(name)
            window.screen[key] = " ".join(sorted(ours))
            area.tag_redraw()


# -- time ----------------------------------------------------------------------------------------------------------------------


def _curve(ctl):
    data = ctl.animation_data
    action = data and data.action
    if not action:
        return None
    if hasattr(action, "layers") and action.layers:
        bag = action.layers[0].strips[0].channelbag(data.action_slot) if action.layers[0].strips else None
        curves = bag.fcurves if bag else ()
    else:
        curves = getattr(action, "fcurves", ())
    return next((f for f in curves if f.data_path == '["time"]'), None)


def is_animated(ctl):
    return _curve(ctl) is not None


def play_day(scene, ctl):
    """One whole day over the frames of the scene, from the present time on. It repeats without a jump."""
    start = ctl["time"] % sky.DAY
    stop_day(ctl)
    for frame, value in ((scene.frame_start, start), (scene.frame_end + 1, start + sky.DAY)):
        ctl["time"] = value
        ctl.keyframe_insert('["time"]', frame=frame)
    for k in _curve(ctl).keyframe_points:
        k.interpolation = "LINEAR"
    ctl["time"] = start


def stop_day(ctl):
    if is_animated(ctl):
        for frame in [k.co.x for k in _curve(ctl).keyframe_points]:
            ctl.keyframe_delete('["time"]', frame=frame)
        ctl["time"] = ctl["time"] % sky.DAY
        ctl.update_tag()
