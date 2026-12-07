#!/usr/bin/env python3
"""Files de Omarchy 4.6 (Folio): que sus ventanas no sigan enseñando una carpeta ya bloqueada,
ni vacía una ya abierta (Omarchy cambió Nautilus por Folio, 2026-12-07).

Con Nautilus bastaba un F5 mandado por Hyprland (filesrefresh.py). Folio solo atiende teclas en
la ventana activa, y tampoco dice por D-Bus qué carpeta muestra cada ventana (comprobado el
2026-12-07). En cambio, vigila con inotify la carpeta que muestra (el inodo, no la ruta) y, si
cambia, vuelve a leer la RUTA. De ahí sale todo:
- Recargar = chmod con el mismo modo a la carpeta que vigila (IN_ATTRIB). No cambia nada más,
  tampoco las fechas. Folio relee la ruta y enseña lo que hay: vacía, «ya no existe» o los archivos.
- Qué muestra cada ventana: su proceso vigila ese inodo (/proc/<pid>/fdinfo, sin preguntarle
  nada a Folio) y su título es el nombre de esa carpeta.
- Cuando ya no vigila nada no hay recarga posible. Pasa en dos casos, y entonces la ventana se
  cierra y se vuelve a abrir en la carpeta, en su workspace y sin quitar el foco:
  · cifrada: al desmontar, Folio recibe IN_UNMOUNT, relee (queda vacía) y deja de vigilar; al
    montar no se entera. Esas ventanas se apuntan al bloquear (folio-<id>.json).
  · «esconder» visible: la ventana que estaba en la carpeta vacía la pierde al desbloquear, porque
    esa carpeta se borra para devolver la de verdad.
"""
import ctypes
import ctypes.util
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess

CLASS = "folio"
IN_DELETE_SELF, IN_ONLYDIR, IN_DONT_FOLLOW = 0x400, 0x01000000, 0x02000000
# Lo más que se mira dentro de una carpeta buscando las subcarpetas que muestra Folio.
WALK_LIMIT = 20000


def hypr(*args):
    cmd = os.environ.get("SFL_HYPRCTL") or shutil.which("hyprctl") or "hyprctl"
    try:
        return subprocess.run([cmd] + list(args), capture_output=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return b""


def windows():
    """Las ventanas de Folio (no sus diálogos de abrir y guardar, que son `folio-chooser`)."""
    try:
        clients = json.loads(hypr("clients", "-j") or b"[]")
    except ValueError:
        return []
    return [c for c in clients if isinstance(c, dict) and c.get("class") == CLASS
            and isinstance(c.get("pid"), int) and re.fullmatch(r"0x[0-9a-f]+", str(c.get("address", "")))]


def _ids(pid, fd):
    out = set()
    with open("/proc/%s/fdinfo/%s" % (pid, fd)) as f:
        for line in f:
            if line.startswith("inotify "):
                v = dict(part.split(":", 1) for part in line.split()[1:] if ":" in part)
                out.add((int(v["ino"], 16), int(v["sdev"], 16)))
    return out


def watched(pid):
    """{(inodo, disco)} de lo que vigila un proceso, según el kernel."""
    out = set()
    try:
        fds = os.listdir("/proc/%d/fd" % pid)
    except OSError:
        return out
    for fd in fds:
        try:
            if os.readlink("/proc/%d/fd/%s" % (pid, fd)) == "anon_inode:inotify":
                out |= _ids(pid, fd)
        except (OSError, KeyError, ValueError):
            continue
    return out


_libc = None


def identity(path):
    """(inodo, disco) de una carpeta tal como los escribe el kernel en fdinfo. El disco de `stat`
    no sirve: en btrfs no es el de fdinfo. Se vigila un instante para leerlo."""
    global _libc
    if _libc is None:
        _libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    fd = _libc.inotify_init1(os.O_CLOEXEC)
    if fd < 0:
        return None
    try:
        if _libc.inotify_add_watch(fd, os.fsencode(path), IN_DELETE_SELF | IN_ONLYDIR | IN_DONT_FOLLOW) < 0:
            return None
        ids = _ids("self", fd)
        return next(iter(ids)) if len(ids) == 1 else None
    except (OSError, KeyError, ValueError):
        return None
    finally:
        os.close(fd)


def watched_dirs(root, wins=None):
    """{ruta: {pid}} de `root` y sus subcarpetas que vigila algún Folio. Todas, no solo la que da
    el título: la vista en columnas vigila también las de arriba, y enseñan sus archivos."""
    wins = windows() if wins is None else wins
    if not wins:
        return {}
    ref = identity(root)
    if ref is None:
        return {}
    want = {}
    for pid in {w["pid"] for w in wins}:
        for ino, dev in watched(pid):
            if dev == ref[1]:
                want.setdefault(ino, set()).add(pid)
    if not want:
        return {}
    out = {root: want[ref[0]]} if ref[0] in want else {}
    try:
        dev = os.lstat(root).st_dev
    except OSError:
        return out
    stack, seen = [root], 0
    while stack and seen < WALK_LIMIT:
        try:
            it = os.scandir(stack.pop())
        except OSError:
            continue
        with it:
            for e in it:
                seen += 1
                try:
                    if not e.is_dir(follow_symlinks=False):
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if st.st_dev != dev:
                    continue
                if st.st_ino in want:
                    out[e.path] = want[st.st_ino]
                stack.append(e.path)
    return out


def touch(path):
    """chmod con el mismo modo: Folio lo ve (IN_ATTRIB) y relee la carpeta; nada más cambia."""
    try:
        os.chmod(path, stat.S_IMODE(os.lstat(path).st_mode))
        return True
    except OSError:
        return False


def showing(found, wins):
    """Las ventanas de esos procesos que se llaman como alguna de esas carpetas."""
    names = {}
    for path, pids in found.items():
        names.setdefault(os.path.basename(path.rstrip("/")), set()).update(pids)
    return [w for w in wins if w["pid"] in names.get(w.get("title"), ())]


def reload(root, wins=None):
    """Recarga las ventanas de Folio en `root` o en una subcarpeta. Devuelve cuántas son."""
    wins = windows() if wins is None else wins
    found = {p: pids for p, pids in watched_dirs(root, wins).items() if touch(p)}
    return len(showing(found, wins))


def watchers(path, wins=None):
    """Las ventanas que muestran justo esa carpeta (sin mirar dentro)."""
    wins = windows() if wins is None else wins
    ref = identity(path) if wins else None
    if ref is None:
        return []
    return showing({path: {w["pid"] for w in wins if ref in watched(w["pid"])}}, wins)


def lua_string(s):
    n = 0
    while "]" + "=" * n + "]" in s:
        n += 1
    return "[" + "=" * n + "[" + s + "]" + "=" * n + "]"


def reopen(wins, path):
    """Cierra esas ventanas y abre otra en `path` en el mismo workspace, sin llevarse el foco."""
    done = 0
    for w in wins:
        ws = (w.get("workspace") or {}).get("id")
        if not isinstance(ws, int) or ws <= 0:
            continue  # un workspace especial: se deja como está
        hypr("dispatch", 'hl.dsp.window.close({ window = "address:%s" })' % w["address"])
        cmd = "[workspace %d silent] %s %s" % (ws, shlex.quote(os.environ.get("SFL_FOLIO") or "folio"), shlex.quote(path))
        hypr("dispatch", "hl.dsp.exec_cmd(%s)" % lua_string(cmd))
        done += 1
    return done


def _tag(title):
    # En el archivo no va el nombre de la carpeta: basta con saber si el título sigue igual.
    return hashlib.sha256(title.encode("utf-8", "surrogateescape")).hexdigest()[:16]


def note(file, root):
    """Antes de desmontar: apunta qué ventanas muestran la carpeta (o algo dentro)."""
    wins = windows()
    found = watched_dirs(root, wins)
    rows = [{"address": w["address"], "pid": w["pid"], "title": _tag(str(w.get("title", "")))}
            for w in showing(found, wins)]
    if rows:
        fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(rows))
    else:
        forget(file)


def noted(file):
    """Las ventanas apuntadas que siguen ahí, en el mismo proceso y con el mismo título (si se
    fue a otra carpeta, no se toca). Borra el archivo."""
    try:
        with open(file) as f:
            rows = json.load(f)
    except (OSError, ValueError):
        rows = []
    forget(file)
    if not isinstance(rows, list) or not rows:
        return []
    keep = {(r.get("address"), r.get("pid"), r.get("title")) for r in rows if isinstance(r, dict)}
    return [w for w in windows() if (w["address"], w["pid"], _tag(str(w.get("title", "")))) in keep]


def forget(file):
    try:
        os.unlink(file)
    except OSError:
        pass
