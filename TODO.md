# Later

## More launchers

The default Minecraft launcher, Prism Launcher and the Modrinth app are done. Version 0.4.0 already looked in the standard folders of four others, and that still works. None of them has been tried with a real installation.

| Launcher | Found in its standard folder since 0.4.0 | Still to do |
| --- | --- | --- |
| CurseForge | yes | moved folders, instance names, version and mod loader |
| ATLauncher | yes | the same |
| MultiMC | yes | moved folders |
| GDLauncher | yes | moved folders, instance names, version and mod loader |
| FTB App | no | everything |
| Technic | no | everything |
| Lunar Client | no | everything |
| Badlion | no | everything |
| Feather | no | everything |

Until then "Add folder..." works for any launcher that has normal instance or saves folders.

## Xaero's Minimap waypoints

Import the waypoints that Xaero's Minimap saves and show them on the map.

## Shaders

For the Blender side. Minecraft shaders work differently from Blender materials, so this needs its own plan.

## Almost every Minecraft version

Support as many versions as possible, also worlds from before 1.13. Those have block numbers instead of names, so they need a table of the old blocks. Today such a world has to be opened once in a newer version.

## Ideas from Mineways

[Mineways](https://github.com/erich666/Mineways) exports Minecraft worlds to other 3D programs.

- Join neighbouring faces of the same block into larger ones. It makes big areas much lighter, but the soft light and colour at every corner would be lost there.
- Export as USD, next to OBJ.
- Every block complete and on its own, for animating them one by one.

## extensions.blender.org

Checked on 1 January 2027 against the [terms](https://extensions.blender.org/terms-of-service/) and the [review guidelines](https://developer.blender.org/docs/features/extensions/moderation/guidelines/). In the way:

- The map window downloads PySide6 and runs as a program of its own (terms 5.1 and 5.2, also for optional features). Ways out: an edition without it, PySide6 as bundled wheels for each system, or a map drawn inside Blender.
- "Blender" may not be part of the name (2.1).
- Settings and test worlds are written to a folder of our own. The guidelines want `bpy.utils.extension_path_user`.
- To ask the moderators: whether textures from the installed game count as something "downloaded from elsewhere".

Pictures for the page: Minecraft's textures belong to Mojang, so pictures with textures of our own are the safe choice. The day's colours and times in `core/sky.py` are numbers from a file of the game; they could be read from the installed game instead.

## Website

Put the project on the Vinomakon website.
