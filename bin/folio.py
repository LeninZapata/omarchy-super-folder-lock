#!/usr/bin/env python3
"""Files de Omarchy 4.6 (Folio): que sus ventanas no sigan enseñando una carpeta ya bloqueada,
ni vacía una ya abierta (Omarchy cambió Nautilus por Folio, 2026-12-07).

Con Nautilus bastaba un F5 mandado por Hyprland (filesrefresh.py). Folio solo atiende teclas en
la ventana activa, y tampoco dice por D-Bus qué carpeta muestra cada ventana (comprobado el
2026-12-07). En cambio, vigila con inotify la carpeta que muestra (el inodo, no la ruta) y, si
cambia, vuelve a leer la RUTA. De ahí sale todo:
- Recargar = chmod con el mismo modo a la carpeta que vigila (IN_ATTRIB). No cambia nada más,
  tampoco las fechas. Folio relee la ruta y enseña lo que hay: vacía, «ya no existe» o los archivos.
  El chmod va al inodo vigilado y a nada más: cada carpeta se abre sin seguir enlaces, desde la
  de arriba ya abierta, se comprueba que es ese inodo y se le hace fchmod (revisión de #16080).
- Qué muestra cada ventana: su proceso vigila ese inodo (/proc/<pid>/fdinfo, sin preguntarle
  nada a Folio) y su título es el nombre de esa carpeta. Un proceso de Folio puede tener varias
  ventanas (Ctrl+N) y el kernel no dice de cuál es cada inodo: entonces dos carpetas con el mismo
  nombre confundirían el título, así que solo cuenta la ventana que está sola en su proceso.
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
from collections import Counter

CLASS = "folio"
IN_DELETE_SELF, IN_ONLYDIR, IN_DONT_FOLLOW = 0x400, 0x01000000, 0x02000000
# Lo más que se mira dentro de una carpeta buscando las subcarpetas que muestra Folio.
WALK_LIMIT = 20000
WALK_DEPTH = 200
# Una carpeta, nunca un enlace (O_NOFOLLOW) ni otra cosa (O_DIRECTORY).
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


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


def open_dir(name, dir_fd=None):
    try:
        return os.open(name, DIR_FLAGS, dir_fd=dir_fd)
    except OSError:
        return None


def _identity_fd(fd):
    """(inodo, disco) de una carpeta ya abierta tal como los escribe el kernel en fdinfo. El disco
    de `stat` no sirve: en btrfs no es el de fdinfo. Se vigila un instante para leerlo."""
    global _libc
    if _libc is None:
        _libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    ifd = _libc.inotify_init1(os.O_CLOEXEC)
    if ifd < 0:
        return None
    try:
        # /proc/self/fd/N lleva a lo abierto, no a lo que haya ahora en la ruta.
        if _libc.inotify_add_watch(ifd, os.fsencode("/proc/self/fd/%d" % fd), IN_DELETE_SELF | IN_ONLYDIR) < 0:
            return None
        ids = _ids("self", ifd)
        return next(iter(ids)) if len(ids) == 1 else None
    except (OSError, KeyError, ValueError):
        return None
    finally:
        os.close(ifd)


def identity(path):
    fd = open_dir(path)
    if fd is None:
        return None
    try:
        return _identity_fd(fd)
    finally:
        os.close(fd)


def _fd_touch(fd):
    """chmod con el mismo modo a lo abierto: Folio lo ve (IN_ATTRIB) y relee la carpeta."""
    try:
        os.fchmod(fd, stat.S_IMODE(os.fstat(fd).st_mode))
        return True
    except OSError:
        return False


def _walk(fd, path, dev, hit, budget, depth=0):
    """Recorre las subcarpetas de la abierta en `fd` abriendo cada una desde ella, sin seguir
    enlaces ni salir del disco, y llama a hit(fd, ruta, inodo) con la subcarpeta ya abierta."""
    if depth >= WALK_DEPTH:
        return
    names = []
    try:
        with os.scandir(fd) as it:
            for e in it:
                budget[0] -= 1
                if budget[0] < 0:
                    break
                try:
                    if e.is_dir(follow_symlinks=False):
                        names.append(e.name)
                except OSError:
                    continue
    except OSError:
        return
    for name in names:
        child = open_dir(name, dir_fd=fd)
        if child is None:
            continue  # ya no está, o ahora es un enlace
        try:
            st = os.fstat(child)
            if st.st_dev != dev:
                continue
            hit(child, os.path.join(path, name), st.st_ino)
            if budget[0] > 0:
                _walk(child, os.path.join(path, name), dev, hit, budget, depth + 1)
        except OSError:
            continue
        finally:
            os.close(child)


def watched_dirs(root, wins=None, refresh=False):
    """{ruta: {pid}} de `root` y sus subcarpetas que vigila algún Folio. Todas, no solo la que da
    el título: la vista en columnas vigila también las de arriba, y enseñan sus archivos.
    Con refresh=True, además, las recarga: el fchmod va a la carpeta abierta y comprobada, no a su
    ruta, y solo entra en el resultado la que se recargó."""
    wins = windows() if wins is None else wins
    if not wins:
        return {}
    top = open_dir(root)
    if top is None:
        return {}
    try:
        ref = _identity_fd(top)
        if ref is None:
            return {}
        want = {}
        for pid in {w["pid"] for w in wins}:
            for ino, dev in watched(pid):
                if dev == ref[1]:
                    want.setdefault(ino, set()).add(pid)
        if not want:
            return {}
        out = {}

        def hit(fd, path, ino):
            if ino in want and (not refresh or _fd_touch(fd)):
                out[path] = want[ino]

        hit(top, root, ref[0])
        _walk(top, root, os.fstat(top).st_dev, hit, [WALK_LIMIT])
        return out
    except OSError:
        return {}
    finally:
        os.close(top)


def touch(path):
    """Recarga `path` en Folio: se abre sin seguir enlaces y el chmod va a lo abierto."""
    fd = open_dir(path)
    if fd is None:
        return False
    try:
        return _fd_touch(fd)
    finally:
        os.close(fd)


def showing(found, wins):
    """Las ventanas que se llaman como alguna de esas carpetas y están solas en su proceso: con
    varias, no se sabe cuál vigila cada carpeta y otra con el mismo nombre se confundiría."""
    alone = Counter(w["pid"] for w in wins)
    names = {}
    for path, pids in found.items():
        names.setdefault(os.path.basename(path.rstrip("/")), set()).update(pids)
    return [w for w in wins if alone[w["pid"]] == 1 and w["pid"] in names.get(w.get("title"), ())]


def reload(root, wins=None):
    """Recarga las ventanas de Folio en `root` o en una subcarpeta. Devuelve cuántas se sabe que
    eran (las de un proceso con varias ventanas también se recargan, pero no se cuentan)."""
    wins = windows() if wins is None else wins
    return len(showing(watched_dirs(root, wins, refresh=True), wins))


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
