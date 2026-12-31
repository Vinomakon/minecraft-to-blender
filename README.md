# MC to Blender

Brings Minecraft Java worlds into Blender, with their real shapes, textures and light. Modded worlds work too. You choose the area on a map and see in 3D what you will get.

![Day, sunset and night of the same import](images/day-night.png)

It comes in two parts that share the same code:

- a **Blender add-on** that imports a world, or exports it as OBJ
- an **app** for Mac and Windows that exports OBJ without Blender

Worlds are only read, never changed.

## What it does

- Reads saves from Minecraft 1.13 up to 26.3, with blocks from mods, and reports what it could not read.
- Uses the textures and models of your own installed game, your mods and your resource packs. None of them are included here.
- Builds what the game draws in code as well: chests, banners with patterns, beds, signs with their text, decorated pots, heads, shulker boxes, bells.
- Colours grass, leaves and water by biome.
- Places real lamps for torches, lava, lanterns and all other light sources, and adds a sky with sun, moon and stars that follow Minecraft's time of day.
- Finds worlds of the default Minecraft launcher, Prism Launcher and the Modrinth app by itself.

![The map window](images/map-window.png)

## You need

- Blender 4.2 or newer for the add-on. It has only been tried in Blender 5.1 on a Mac with Apple silicon.
- Minecraft Java Edition, installed and started once, for the shapes and textures. The version of your world is best; otherwise the nearest one is used.
- About 130 MB for the map window. It is downloaded once, after you press a button.

## Install the add-on

1. Download `mc_to_blender-….zip` from the [releases](../../releases). Do not unpack it.
2. In Blender: Edit > Preferences > Get Extensions > arrow menu at the top right > Install from Disk.
3. In the 3D Viewport press N and open the **Minecraft** tab.
4. Press **Choose on Map**. Choose a world, an area, the height and the options, then press **Import into Blender**.

The first time, the button reads "Download and Set Up the Map". It gets PySide6 and numpy from pypi.org into a folder of their own. For that, Blender needs "Allow Online Access" (Preferences > System). The panel also works without the map.

After an import, **Import** in the panel repeats it with the same choice.

## Start the app

Download the source code and double-click `Start app (Mac).command` or `Start app (Windows).bat`. The first start downloads what the window needs. It uses Python 3.10 or newer, or the Python inside Blender if there is no other.

## The map window

It is the same in the app and in Blender. Only the orange button differs.

- **World button, top left:** all worlds, by launcher and instance. "Add folder…" takes an instance, a folder of instances, a saves folder or one world.
- **Map:** drag inside the orange frame to move it, drag its edges or corners to resize it, or press "New area" and draw one. Drag next to the frame to move the map, use the wheel or pinch to zoom.
- **Height, on the right:** drag the two lines. Only what is between them is used.
- **3D view:** exactly what you will get. Above 200,000 columns or about 3.5 million faces it becomes a simplified ground.
- **Options and packs:** resource packs and their order, single mods, water, plants and small things, light and sky, texture size, zero point, one or several objects, and the game version. Kept for each world.

The settings are kept in `~/Library/Application Support/MC to Blender` (Mac) or `%LOCALAPPDATA%\MC to Blender` (Windows).

## Light and time of day

An import brings its own light. You find the controls in the panel under **Light and Sky**:

- **Ticks**, the time of day, goes from 0 to 24000 like in the game: 0 is sunrise, 6000 noon, 12000 sunset, 18000 midnight. It starts with the time saved in the world and can have keyframes.
- **Animate a Full Day** animates one day over the number of frames you choose.
- **Block Light, Sun and Moon, Sky Light** change the strength of each kind. **Sun Tilt** leans the path of the sun, which goes straight over your head in Minecraft.

"Lamps" makes real Blender lights. Neighbouring sources share one, so that a lava lake does not become a thousand lamps. "Painted" uses the light that is saved in the world instead: fast, without shadows from lamps, and always as bright as in the game. Both work in EEVEE and Cycles.

If your scene already has a world of its own, it stays, and a button in the panel switches to the Minecraft sky. The sky can be removed again, and then your old world returns.

What matches the game: which blocks give light and how much, the times and colours of the sky, stars, sunrise and sunset, and the moon phase. What does not: lamps have the colour of their block, while the game uses one warm white. Lamps fade like real light, while the game's light gets one level weaker per block. Clouds and weather are missing. In EEVEE, some of the sky's soft light also reaches closed rooms; Cycles does this right.

### For your own shaders

The light is kept apart from the textures. Every mesh has two attributes that you can use in any material:

- `mc_light` (colour, per corner): red is the light from blocks, green the light from the sky, blue the light the block gives off itself. 1 is level 15.
- `mc_kind` (whole number, per face): what a face belongs to, such as water, leaves or a light source. The list is `KINDS` in `core/mesher.py`.

All glowing materials share one node group, "Minecraft Light", so a change there changes all of them.

## Test worlds

The world list has a group "Test worlds". Its five worlds are built by code on your computer (`core/testworlds.py`), in the settings folder and never among your saves:

| World | Shows |
| --- | --- |
| Lighting Test | light sources of every strength, dark rooms, water, lava |
| Biome Tint Test | grass, leaves, vines and water in 16 biomes, redstone and stems |
| Colour Test | everything that can be dyed, in 16 colours |
| Shape Test | stairs, fences, doors, beds, heads, signs, things under water |
| All Blocks Test | every block of your newest installed Minecraft version |

## Not tried yet, or missing

- Not tried: Windows, Blender versions other than 5.1, light sources from mods in a real modpack, the light of the End.
- CurseForge, ATLauncher, MultiMC and GDLauncher are looked for in their standard folders only, and have not been tried with a real installation.
- No worlds from before 1.13. Open them once in a newer version first.
- No entities: mobs, item frames, armour stands. Copper golem statues are missing too.
- Player heads all look like Steve, because a save only holds a web link to the player's skin.
- Sign text has no bold or italics, and letters such as Chinese are missing.
- No connected textures (Continuity / OptiFine CTM).
- Mod models in OBJ or fully code-drawn form become boxes.
- No glTF or FBX export.

Ideas for later are in [TODO.md](TODO.md).

## For developers

| Command | Does |
| --- | --- |
| `python3 -m unittest discover tests` | runs the tests (needs numpy) |
| `blender --command extension build --source-dir mc_to_blender --output-dir dist` | builds the add-on's zip |

Nothing in `core/` imports Blender or Qt, and Blender never imports `app/`.

- `core/world.py` reads saves. It keeps no list of known blocks. Bad chunks are skipped and reported.
- `core/assets.py` stacks game jar < mods (and jars inside them) < resource packs.
- `core/bake.py` turns block states into quads, `core/special.py` those that the game draws in code. `core/mesher.py` builds the visible faces and finds the light sources. `core/defaults.py` fills in block properties that 26.3 no longer saves.
- `core/light.py` knows how much light blocks give and joins lamps. `core/sky.py` holds the day: colours, stars and the path of the sun.
- `core/looks.py` decides what glows and which colour unknown blocks get.
- `core/job.py` runs one conversion from start to end. `core/obj.py` writes OBJ, MTL and textures. A new export format goes next to it.
- `core/launchers.py` finds the instances of launchers, `core/detect.py` the worlds, packs, mods and game files in them. No account data is read.
- `core/worldmap.py` draws the map and the side view, `core/preview.py` cuts the 3D view into pieces, `core/packinfo.py` reads names and pictures of packs and mods.
- `core/picker.py` runs the map window for Blender as a program of its own, as Blender's Python has no PySide6. The choice comes back as a small file (`core/handover.py`). `map_window.py` looks for it a few times a second, so Blender never waits.
- `scene.py`, `lighting.py`, `ops.py`, `ui.py` and `map_window.py` are the Blender side. `app/` is the app and the map window.

## Licence

GPL-3.0-or-later, see [LICENSE](LICENSE).

This is not an official Minecraft product. It is not approved by or associated with Mojang or Microsoft. The pictures show worlds made for this project, with textures of Minecraft.
