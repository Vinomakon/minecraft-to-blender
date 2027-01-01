"""Makes the two files of a release, so that Blender can find and install updates by itself:

    python3 make_release.py [path to Blender]

It builds the add-on into dist/ and puts a copy next to an index.json in dist/release. Both files belong to the same
GitHub release. Nothing is uploaded.
"""
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE, DIST = os.path.join(HERE, "mc_to_blender"), os.path.join(HERE, "dist")
RELEASE = os.path.join(DIST, "release")
MAC = "/Applications/Blender.app/Contents/MacOS/Blender"


def blender(*command):
    program = sys.argv[1] if len(sys.argv) > 1 else shutil.which("blender") or MAC
    done = subprocess.run([program, "--command", "extension", *command], capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"Blender could not do this: {' '.join(command)}\n{done.stdout}{done.stderr}")


def main():
    with open(os.path.join(SOURCE, "blender_manifest.toml"), encoding="utf-8") as f:
        manifest = dict(re.findall(r'^(id|version) = "(.+)"', f.read(), re.M))
    name = f"{manifest['id']}-{manifest['version']}.zip"
    os.makedirs(DIST, exist_ok=True)
    blender("build", "--source-dir", SOURCE, "--output-dir", DIST)
    # Only the newest version may be in the list, so this folder starts empty.
    shutil.rmtree(RELEASE, ignore_errors=True)
    os.makedirs(RELEASE)
    shutil.copy2(os.path.join(DIST, name), RELEASE)
    blender("server-generate", "--repo-dir", RELEASE)
    with open(os.path.join(RELEASE, "index.json"), encoding="utf-8") as f:
        listed = [(e["id"], e["version"], e["archive_url"]) for e in json.load(f)["data"]]
    if listed != [(manifest["id"], manifest["version"], "./" + name)]:
        sys.exit(f"The list is not as expected: {listed}")
    print(f"Attach both files in {RELEASE} to the release v{manifest['version']}:\n  {name}\n  index.json")


if __name__ == "__main__":
    main()
