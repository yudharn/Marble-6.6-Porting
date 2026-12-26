#!/usr/bin/env python3
"""Let the converter installer read an ext4 vendor / vendor_dlkm.

usage: ext4fix.py INPUT.zip OUTPUT.zip
The rebuilt partitions are EROFS, so the first-stage fstab in vendor_boot also
gets an erofs line for /vendor and /vendor_dlkm. Without one the install stops.
"""
import sys
import zipfile

HELPERS = '''def erofs_fstab(text):
    lines = text.split("\\n")
    rows = [line.split() for line in lines]
    have = {r[1] for r in rows if len(r) >= 5 and not r[0].startswith("#") and r[2] == "erofs"}
    out = []
    for line, r in zip(lines, rows):
        if (len(r) >= 5 and not r[0].startswith("#") and r[2] == "ext4"
                and r[1] in ("/vendor", "/vendor_dlkm") and r[1] not in have):
            out.append(" ".join((r[0], r[1], "erofs", "ro", r[4])))
            have.add(r[1])
        out.append(line)
    return "\\n".join(out), have


def add_erofs_fstab(image):
    from image_layout import vendor_parts, raw_cpio, parse_cpio, rebuild_vendor
    entries = parse_cpio(raw_cpio(vendor_parts(image)[1]))
    tables = [n for n in entries
              if n.rsplit("/", 1)[-1].startswith("fstab.") and entries[n][0][1] & 0o170000 == 0o100000]
    if not tables:
        raise ValueError("No fstab in vendor_boot; cannot confirm EROFS boot support")
    changed = False
    checked = 0
    for name in tables:
        fields, body = entries[name]
        text, have = erofs_fstab(body.decode())
        mounts = {r[1] for r in (line.split() for line in text.split("\\n"))
                  if len(r) >= 5 and not r[0].startswith("#")}
        wanted = mounts & {"/vendor", "/vendor_dlkm"}
        if not wanted:
            continue
        checked += 1
        missing = wanted - have
        if missing:
            raise ValueError(f"{name}: no EROFS entry possible for {sorted(missing)}")
        if text.encode() != body:
            entries[name] = (fields, text.encode())
            changed = True
            print(f"Added EROFS lines to {name}", flush=True)
    if not checked:
        raise ValueError("No vendor mount in vendor_boot fstab")
    return rebuild_vendor(image, entries) if changed else image


'''

OLD_MOUNT = ('        subprocess.run(["mount", "-t", "erofs", "-o", "ro,nosuid,nodev,noexec", device, folder], check=True)\n')
NEW_MOUNT = ('        if subprocess.run(["mount", "-t", "erofs", "-o", "ro,nosuid,nodev,noexec", device, folder]).returncode:\n'
             '            subprocess.run(["mount", "-t", "ext4", "-o", "ro,noload,nosuid,nodev,noexec", device, folder], check=True)\n')


def once(text, old, new):
    if text.count(old) != 1:
        raise SystemExit(f"stage.py: anchor not found once: {old!r}")
    return text.replace(old, new)


def patch_stage(text):
    text = once(text, OLD_MOUNT, NEW_MOUNT)
    text = once(text, "@contextmanager\ndef mounted(path, work):",
                HELPERS + "@contextmanager\ndef mounted(path, work):")
    text = once(text, 'target("vendor_boot").write_bytes(recipes.boot_stage(',
                'target("vendor_boot").write_bytes(add_erofs_fstab(recipes.boot_stage(')
    return once(text, 'module_metadata=metadata.get("vendor_boot")))',
                'module_metadata=metadata.get("vendor_boot"))))')


def main(source, output):
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(output, "x") as new:
        for info in old.infolist():
            data = old.read(info)
            if info.filename == "stage/stage.py":
                data = patch_stage(data.decode()).encode()
            new.writestr(info, data)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
