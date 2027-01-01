# Chunkport

*Import Minecraft worlds as meshes*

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
- If you want: real lamps for torches, lava, lanterns and all other light sources, and a sky with sun, moon and stars that follow Minecraft's time of day.
- Finds worlds of the default Minecraft launcher, Prism Launcher and the Modrinth app by itself.

![The map window](images/map-window.png)

## You need

- Blender 4.2 or newer for the add-on. It has only been tried in Blender 5.1 on a Mac with Apple silicon.
- Minecraft Java Edition, installed and started once, for the shapes and textures. The version of your world is best; otherwise the nearest one is used.
- About 130 MB for the map window. It is downloaded once, after you press a button.

## Install the add-on

1. Download `chunkport-….zip` from the [releases](../../releases). Do not unpack it.
2. In Blender: Edit > Preferences > Get Extensions > arrow menu at the top right > Install from Disk.
3. In the 3D Viewport press N and open the **Minecraft** tab.
4. Press **Choose on Map**. Choose a world, an area, the height and the options, then press **Import into Blender**.

The first time, the button reads "Download and Set Up the Map". It gets PySide6 and numpy from pypi.org into a folder of their own. For that, Blender needs "Allow Online Access" (Preferences > System). The panel also works without the map.

### Get updates

Blender can look for new versions itself and install them. This works from the first release that has an `index.json` among its files, and only while this project is public.

1. If you installed the add-on from a zip, uninstall it first: Preferences > Add-ons > Chunkport > Uninstall. Your settings and the map window's files stay. Otherwise you would have it twice. Up to version 0.7.2 it was called "MC to Blender"; uninstall that one too.
2. Preferences > Get Extensions > Repositories (top right) > **+** > Add Remote Repository.
3. URL: `https://github.com/Vinomakon/minecraft-to-blender/releases/latest/download/index.json`
4. Tick **Check for Updates on Startup** and press Create. Blender needs "Allow Online Access" for this (Preferences > System).
5. Search for "Chunkport" under Get Extensions and press Install.

When there is a new version, Blender shows it under Get Extensions with an **Update** button. Restart Blender afterwards.

### Import again

After an import, **Import** in the panel repeats it with the same choice.

## Start the app

Download the source code and double-click `Start app (Mac).command` or `Start app (Windows).bat`. The first start downloads what the window needs. It uses Python 3.10 or newer, or the Python inside Blender if there is no other.

## The map window

It is the same in the app and in Blender. Only the orange button differs.

- **World button, top left:** all worlds, by launcher and instance. "Add folder…" takes an instance, a folder of instances, a saves folder or one world.
- **Map:** drag inside the orange frame to move it, drag its edges or corners to resize it, or press "New area" and draw one. Drag next to the frame to move the map, use the wheel or pinch to zoom.
- **Height, on the right:** drag the two lines. Only what is between them is used.
- **3D view:** exactly what you will get. Above 200,000 columns or about 3.5 million faces it becomes a simplified ground.
- **Options and packs:** resource packs and their order, single mods, water, small blocks such as plants, light and sky, texture size, zero point, one or several objects, and the game version. Kept for each world.

The settings are kept in `~/Library/Application Support/Chunkport` (Mac) or `%LOCALAPPDATA%\Chunkport` (Windows). If you used a version before 0.8.0, the folder is still called `MC to Blender`.

## Light and time of day

Light and sky are off at first, so that the view stays fast. Two switches in the panel under **Light and Sky** turn them on and off at any time, also for worlds that are already imported. The rows below a switch are grey while it is off.

**Block Lights** is the light of torches, lava and everything else that glows:

- **In-Game** is the light that is saved in the world: without shadows, and always as bright as in the game.
- **Lamps** makes real Blender lights. Neighbouring sources share one, so that a lava lake does not become a thousand lamps. **Most Lamps** is the limit for the next import.
- **Shadows in View** shows the shadows of the lamps in the 3D view as well. Renders always have them, but in the view they make turning slow: with 400 lamps, one picture took 0.36 seconds instead of 0.01 on an M5 Pro. Without them, lamps also shine through walls in the view.

**Sun, Moon, Sky** replaces the world of your scene with Minecraft's sky. Your own world comes back when you switch it off, and your own lights are never changed.

- **Ticks**, the time of day, goes from 0 to 24000 like in the game: 0 is sunrise, 6000 noon, 12000 sunset, 18000 midnight. It starts with the time saved in the world and can have keyframes.
- **Animate Day** animates one day over the frames of your scene.
- **Sky** and **Sun and Moon** change the strength of each. **Sun Tilt** leans the path of the sun, which goes straight over your head in Minecraft.

Both work in EEVEE and Cycles. Imports made with version 0.7.0 need a new import for this. For imports made with 0.7.1, switch **Sun, Moon, Sky** off and on once: this removes a fault that could turn the whole view white.

What matches the game: which blocks give light and how much, the times and colours of the sky, stars, sunrise and sunset, and the moon phase. What does not: lamps have the colour of their block, while the game uses one warm white. Lamps fade like real light, while the game's light gets one level weaker per block. Clouds and weather are missing. In EEVEE, some of the sky's soft light also reaches closed rooms; Cycles does this right.

### For your own shaders

The light is kept apart from the textures. Every mesh has two attributes that you can use in any material:

- `mc_light` (colour, per corner): red is the light from blocks, green the light from the sky, blue the light the block gives off itself. 1 is level 15.
- `mc_kind` (whole number, per face): what a face belongs to, such as water, leaves or a light source. The list is `KINDS` in `core/mesher.py`.

All materials share one node group, "Minecraft Light", so a change there changes all of them.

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
| `blender --command extension build --source-dir chunkport --output-dir dist` | builds the add-on's zip |
| `python3 make_release.py` | builds the zip and the `index.json` for a release, in `dist/release` |

For a release: raise the version in `blender_manifest.toml`, run `make_release.py`, and attach **both** files from `dist/release` to a new GitHub release. Blender reads `index.json` of the latest release, so a release without it, or with a zip from another build, breaks updates. Drafts and pre-releases do not count as latest.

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
