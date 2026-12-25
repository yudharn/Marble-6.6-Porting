#!/usr/bin/env python3
"""Add the "bakasu" variant to the upstream scripts, in the runner checkout only.

Upstream files stay untouched in git, so "Sync fork" keeps working. Every edit
must match exactly once, otherwise the build stops here.
"""
from pathlib import Path
import shutil

repo = Path(__file__).resolve().parents[1]


def edit(name, old, new):
    path = repo / name
    text = path.read_text()
    if text.count(old) != 1:
        raise SystemExit(f"{name}: anchor not found once: {old!r}")
    path.write_text(text.replace(old, new))


SOURCES = r'''bakasu)
    # Full history: BakaSU derives its version code from the commit count.
    git clone -q https://github.com/Baka-SU/BakaSU.git src/BakaSU
    git -C src/BakaSU checkout -q "${BAKASU_REF:-main}"
    test -d src/drivers/kernelsu && test ! -L src/drivers/kernelsu
    mv src/drivers/kernelsu "$root/unused-kernelsu"
    ln -s ../BakaSU/kernel src/drivers/kernelsu
    echo "$(nova_lock susfs patch_sha256)  $repo/$(nova_lock susfs patch)" |
        sha256sum --quiet -c -
    git -C src apply "$repo/$(nova_lock susfs patch)"
    test -f src/fs/susfs.c
    git clone -q https://github.com/maxsteeel/nomount.git src/NoMount
    git -C src/NoMount checkout -q "${NOMOUNT_REF:-master}"
    ln -s ../NoMount/kernel/src src/fs/nomount
    printf '\nobj-$(CONFIG_NOMOUNT) += nomount/\n' >> src/fs/Makefile
    last=$(grep -n '^endmenu' src/fs/Kconfig | tail -n1 | cut -d: -f1)
    sed -i "$((last - 1))a source \"fs/nomount/Kconfig\"" src/fs/Kconfig
    grep -qx 'source "fs/nomount/Kconfig"' src/fs/Kconfig
    {
        echo "BakaSU $(git -C src/BakaSU rev-parse HEAD)"
        echo "NoMount $(git -C src/NoMount rev-parse HEAD)"
    } > "$root/root-versions.txt"
    ;;
'''

edit("ci/marble-sources.sh", "nova)\n    # The Nova", SOURCES + "nova)\n    # The Nova")
edit("ci/marble-sources.sh", 'bash src/scripts/kconfig/merge_config.sh',
     'if [ "$VARIANT" = bakasu ]; then\n'
     '    fragments+=("$repo/config/kernels/bakasu.fragment")\n'
     'fi\n'
     'bash src/scripts/kconfig/merge_config.sh')

BUILD = "ci/marble-build.py"
edit(BUILD, '"CONFIG_KSU=y" if nova else', '"CONFIG_KSU=y" if nova or bakasu else')
edit(BUILD, 'nova = os.environ["VARIANT"] == "nova"\n',
     'nova = os.environ["VARIANT"] == "nova"\n    bakasu = os.environ["VARIANT"] == "bakasu"\n')
edit(BUILD, "(not nova and line.startswith((", "(not nova and not bakasu and line.startswith((")
edit(BUILD, 'not nova and line.startswith("CONFIG_")', 'not nova and not bakasu and line.startswith("CONFIG_")')
edit(BUILD, "    for line in actual:\n        if (not nova",
     '    if bakasu:\n'
     '        want = {"CONFIG_KSU_SUSFS=y", "CONFIG_NOMOUNT=y"}\n'
     '        if want - actual:\n'
     '            raise ValueError(sorted(want - actual))\n'
     "    for line in actual:\n        if (not nova")

VERIFY = "ci/marble-verify.py"
edit(VERIFY, 'else:\n    if b"v3.0.0-5a3ec414@builtin-new"',
     'elif os.environ["VARIANT"] == "rootless":\n    if b"v3.0.0-5a3ec414@builtin-new"')

shutil.copyfile(repo / "config/kernels/nova.config", repo / "config/kernels/bakasu.config")
# Custom kernel release. Every place that pins the old name must change together.
OLD_RELEASE = "6.6.165-4k-marble-r1"
NEW_RELEASE = "6.6.165-Rebuild-By-Yudharn"

edit("config/kernels/bakasu.config", 'CONFIG_LOCALVERSION="-4k-marble-r1"',
     'CONFIG_LOCALVERSION="-Rebuild-By-Yudharn"')
edit("config/upstream-lock.json", f'"kernel_release": "{OLD_RELEASE}"',
     f'"kernel_release": "{NEW_RELEASE}"')
edit("ci/marble_kmi.py", f'EXPECTED = "{OLD_RELEASE} ', f'EXPECTED = "{NEW_RELEASE} ')

print("bakasu variant ready")
