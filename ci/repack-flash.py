#!/usr/bin/env python3
"""Put our Image and modules into the 5.10 -> 6.6 converter ZIP.

usage: repack-flash.py BASE.zip IMAGE MODULES_DIR OUTPUT.zip

The installer keeps its internal "nova" slot name; only the content is ours.
Base: Marble-6.6.165-Marble-Universal-Ports-Skyward (AMD178B kernel port).
"""
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import zipfile

SLOT = "nova"
LABEL = os.environ.get("KERNEL_LABEL", "BakaSU SUSFS NoMount")
COMPONENTS = f"payload/{SLOT}/components.zip"
LAYOUT = f"payload/{SLOT}/module-layout.json"
STAGE = "stage/stage.py"
BASE_RELEASE = "6.6.165-4k-marble-r1"
LOCK = Path(__file__).resolve().parents[1] / "config/upstream-lock.json"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def dump(obj):
    return json.dumps(obj, indent=1, sort_keys=True).encode()


def swap_modules(old_zip, layout, modules):
    recipe = json.loads(old_zip.read("recipe.json"))
    blobs = {}
    for label, actions, count in (
            ("vendor_boot", recipe["vendor_boot"]["paths"], 86),
            ("vendor_dlkm", recipe["filesystem"]["vendor_dlkm"], 441)):
        names = [p for p in actions if p.endswith(".ko")]
        if len(names) != count:
            raise SystemExit(f"{label}: base has {len(names)} modules, expected {count}")
        for path in names:
            name = Path(path).name
            if name not in modules:
                raise SystemExit(f"{label}: build has no {name}")
            data = modules[name]
            key = "files/" + sha(data)
            blobs[key] = data
            entry = layout[label][path]
            if label == "vendor_boot":
                # cpio header fields; index 6 is the file size
                if entry[6] != len(old_zip.read(actions[path]["payload"])):
                    raise SystemExit(f"Unexpected cpio layout: {path}")
                entry[6] = len(data)
            else:
                entry["sha256"] = sha(data)
            actions[path]["payload"] = key

    used = {a["payload"] for a in recipe["vendor_boot"]["paths"].values() if "payload" in a}
    used.add(recipe["vendor_boot"]["dtb"])
    for actions in recipe["filesystem"].values():
        used |= {a["payload"] for a in actions.values() if "payload" in a}

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new_zip:
        for key in sorted(used):
            new_zip.writestr(key, blobs[key] if key in blobs else old_zip.read(key))
        new_zip.writestr("recipe.json", dump(recipe))
    return out.getvalue()


def patch_installer(text):
    start = text.index("    option=$(choose \"\u9009\u62e9 6.6.165")
    end = text.index("    ui \"\u5df2\u9009\u62e9 / Selected:", start)
    fixed = f"    variant={SLOT}; variant_label=\"{LABEL}\"\n"
    return text[:start] + fixed + text[end:]


def patch_stage(text, release):
    """The installer on the phone also pins the release name."""
    old = f'kernel_name(kernel) != "{BASE_RELEASE}"'
    if text.count(old) != 1:
        raise SystemExit("stage.py: release check not found once")
    return text.replace(old, f'kernel_name(kernel) != "{release}"')


def main(base_path, image_path, modules_dir, output_path):
    release = json.loads(LOCK.read_text())["kernel_release"]
    image = Path(image_path).read_bytes()
    if f"Linux version {release} ".encode() not in image:
        raise SystemExit(f"Image release is not {release}")
    modules = {}
    for path in Path(modules_dir).rglob("*.ko"):
        if path.name in modules:
            raise SystemExit(f"Duplicate module: {path.name}")
        modules[path.name] = path.read_bytes()

    with zipfile.ZipFile(base_path) as base:
        layout = json.loads(base.read(LAYOUT))
        with zipfile.ZipFile(io.BytesIO(base.read(COMPONENTS))) as old:
            components = swap_modules(old, layout, modules)
        layout_bytes = dump(layout)

        profile = json.loads(base.read("profile.json"))
        binding = profile["run50836339879"][SLOT]
        binding.update(image=sha(image), components=sha(components), layout=sha(layout_bytes))
        binding.pop("cert", None)

        replaced = {
            f"kernels/{SLOT}": image,
            COMPONENTS: components,
            LAYOUT: layout_bytes,
            "profile.json": dump(profile),
            STAGE: patch_stage(base.read(STAGE).decode(), release).encode(),
            "install.sh": patch_installer(base.read("install.sh").decode()).encode(),
        }
        with zipfile.ZipFile(output_path, "x") as out:
            for info in base.infolist():
                if info.filename.startswith(("kernels/rootless", "payload/rootless/")):
                    continue
                data = replaced.pop(info.filename, None)
                if data is None:
                    data = base.read(info)
                # Keeps each entry's compression; components.zip must stay stored.
                out.writestr(info, data)
        if replaced:
            raise SystemExit(f"Base ZIP is missing: {sorted(replaced)}")


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
