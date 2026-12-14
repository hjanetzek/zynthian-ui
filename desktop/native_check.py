#!/usr/bin/env python3
"""Check that zynthian's native libraries have every function this zynthian-ui's Python calls.

Usage: native_check.py [--quiet] UI_DIR [LIB...]
  UI_DIR  the zynthian-ui tree whose Python is checked (its zyncoder: the zyncoder package or link)
  LIB     the libraries to check, as loaded (default: zynthian_paths.native_lib's choice for each,
          i.e. ZYNTHIAN_LIB_DIR, else the build directory)

A checkout run on an older package's libraries (desktop/run_checkout.sh) fails late, with an
AttributeError ("undefined symbol: getPatternState") when the code first calls a function the
library doesn't have: at load for the functions an __init__ calls, much later for others. This
looks for the calls (`libseq.NAME`, `lib_zyncore.NAME`, ...) in the Python sources, keeps those the
tree's own C sources of the library define (zynlibs/<lib>/, zyncoder's files of the desktop build:
calls of hardware modules a desktop zyncore doesn't have, and of functions no source defines, are
not the package's fault) and reports the ones missing in the library's dynamic symbol table
(nm -D). Calls guarded by hasattr(lib, "NAME") are optional and not reported. Exit status: 0 all
there, 1 something missing, 2 couldn't check (no nm).
"""

import os
import re
import shutil
import subprocess
import sys

# library: (the names its wrapper objects have in the sources, where to look; "" = the whole tree)
LIBS = {
    "libzyncore.so": (("lib_zyncore",), ""),
    "libzynseq.so": (("libseq",), ""),
    "libzynmixer.so": (("lib_zynmixer",), ""),
    "libzynaudioplayer.so": (("libaudioplayer",), ""),
    "libzynsmf.so": (("libsmf",), ""),
    "libzynclippy.so": (("libclippy",), ""),
    "libzynaudio2midi.so": (("self.lib",), "zyngine/zynthian_engine_audio2midi.py"),
    "libzyntpi.so": (("self.lib",), "zynlibs/zyntpi/zyntpi.py"),
}
# The C sources defining each library's API, as this tree has them. zyncoder: the files of the
# desktop build (ZYNTHIAN_WIRING_LAYOUT=DUMMIES: zyncontrol_none.c, no encoders/zynaptik/zyntof)
SOURCES = {
    "libzyncore.so": ("zyncoder", ("zyncore.c", "zyncontrol_none.c", "zynmidirouter.c", "zynmaster.c")),
    "libzynmixer.so": ("zynlibs/zynmixer", None),
}
BUILD_DIRS = {
    "libzyncore.so": "zyncoder/build",
    "libzynaudio2midi.so": "zynlibs/zynaudio2midi/build",
    "libzyntpi.so": "zynlibs/zyntpi/build",
}
# Functions only some builds have, called in a try (zynthian_gui: libzynseq's mimalloc statistics)
OPTIONAL = {"print_mimalloc_stats"}
SKIP_DIRS = {".git", "tests", "__pycache__", "build", ".venv", "node_modules"}


def py_files(root, sub):
    path = os.path.join(root, sub)
    if os.path.isfile(path):
        yield path
        return
    for dirpath, dirnames, filenames in os.walk(path, followlinks=True):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for f in filenames:
            if f.endswith(".py"):
                yield os.path.join(dirpath, f)


def used_functions(ui_dir, names, sub):
    """{function: first file:line} called through the wrapper names, minus hasattr-guarded ones"""
    alt = "|".join(re.escape(n) for n in names)
    # also through attributes (self.libseq.NAME, zynseq.libseq.NAME): a name not part of a longer one
    call = re.compile(rf"(?<!\w)(?:{alt})\.([A-Za-z_]\w*)")
    guarded = re.compile(rf"hasattr\(\s*(?:[\w.]*\.)?(?:{alt})\s*,\s*['\"](\w+)['\"]")
    used, optional = {}, set()
    for path in py_files(ui_dir, sub):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
        except OSError:
            continue
        for n, line in enumerate(lines, 1):
            code = line.split("#", 1)[0]
            optional.update(guarded.findall(code))
            for fn in call.findall(code):
                if not fn.startswith("_"):
                    used.setdefault(fn, f"{os.path.relpath(path, ui_dir)}:{n}")
    return {fn: where for fn, where in used.items() if fn not in optional and fn not in OPTIONAL}


DEFINITION = re.compile(r"^[A-Za-z_][\w \t*&:<>,]*?\b([A-Za-z_]\w*)\s*\([^;]*$")


def defined_functions(ui_dir, fname):
    """Functions the tree's C sources of library fname define (None: no sources)"""
    sub, files = SOURCES.get(fname, (f"zynlibs/{fname[3:-3]}", None))
    src = os.path.join(ui_dir, sub)
    if not os.path.isdir(src):
        return None
    if files is None:
        files = [f for f in os.listdir(src) if f.endswith((".c", ".cpp"))]
    names = set()
    for f in files:
        try:
            with open(os.path.join(src, f), encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    m = DEFINITION.match(line)
                    # a C++ method (Class::name) isn't a function of the library's C API
                    if m and not line[:m.start(1)].rstrip().endswith("::"):
                        names.add(m.group(1))
        except OSError:
            pass
    return names or None


def exported(lib):
    out = subprocess.run(["nm", "-D", "--defined-only", lib], capture_output=True, text=True)
    if out.returncode != 0:
        return None
    return {line.split()[-1].split("@")[0] for line in out.stdout.splitlines() if line.strip()}


def default_lib(ui_dir, fname):
    lib_dir = os.environ.get("ZYNTHIAN_LIB_DIR", "")
    if lib_dir and os.path.isfile(os.path.join(lib_dir, fname)):
        return os.path.join(lib_dir, fname)
    build = BUILD_DIRS.get(fname, f"zynlibs/{fname[3:-3]}/build")
    return os.path.join(ui_dir, build, fname)


def main(argv):
    quiet = "--quiet" in argv
    args = [a for a in argv if a != "--quiet"]
    if not args:
        print(__doc__, file=sys.stderr)
        return 2
    ui_dir = os.path.realpath(args[0])
    libs = args[1:] or [default_lib(ui_dir, f) for f in LIBS]
    if not shutil.which("nm"):
        print("native check: no nm (binutils), not checked", file=sys.stderr)
        return 2
    status = 0
    for lib in libs:
        fname = os.path.basename(lib)
        if fname not in LIBS or not os.path.isfile(lib):
            continue
        symbols = exported(lib)
        if symbols is None:
            print(f"native check: can't read {lib}", file=sys.stderr)
            continue
        names, sub = LIBS[fname]
        defined = defined_functions(ui_dir, fname)
        if defined is None:
            print(f"native check: no sources of {fname} in {ui_dir}, not checked", file=sys.stderr)
            continue
        missing = {fn: w for fn, w in used_functions(ui_dir, names, sub).items()
                   if fn in defined and fn not in symbols}
        if missing:
            status = 1
            print(f"WARNING: {os.path.realpath(lib)} is older than this zynthian-ui: it lacks "
                  f"{len(missing)} function(s) the Python calls (AttributeError when they are used):")
            for fn, where in sorted(missing.items(), key=lambda kv: kv[1]):
                print(f"  {fn}  ({where})")
        elif not quiet:
            print(f"native check: {os.path.realpath(lib)}: ok")
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
