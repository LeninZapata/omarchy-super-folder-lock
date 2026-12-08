"""bin/folio.py y su uso en folderlock.py: las ventanas de Files (Folio) se recargan al bloquear y
desbloquear. Folio de mentira: un proceso que vigila carpetas con inotify (la misma máscara que
Qt) y escribe sus eventos; `hyprctl` falso con su ventana, que anota lo que se le manda."""
import json
import os
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_folderlock import Sandbox, KEY  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "bin"))
import folio  # noqa: E402

# Vigila las carpetas que recibe y escribe «<n> <máscara>» por evento (n = su orden).
WATCHER = r'''
import ctypes, os, struct, sys
libc = ctypes.CDLL("libc.so.6", use_errno=True)
fd = libc.inotify_init1(0)
wds = {libc.inotify_add_watch(fd, p.encode(), 0x7c4): i for i, p in enumerate(sys.argv[2:])}
print("ready", flush=True)
out = open(sys.argv[1], "a")
while True:
    buf = os.read(fd, 4096); i = 0
    while i + 16 <= len(buf):
        wd, mask, _c, n = struct.unpack_from("iIII", buf, i); i += 16 + n
        out.write("%d %x\n" % (wds.get(wd, -1), mask)); out.flush()
'''
IN_ATTRIB = 0x4


class FolioTest(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.addCleanup(self.sb.clean)
        self.events = os.path.join(self.sb.base, "events")
        self.sent = os.path.join(self.sb.base, "sent")
        self.clients = os.path.join(self.sb.base, "clients.json")
        fake = os.path.join(self.sb.base, "hyprctl")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\nif [ "$1" = clients ]; then cat "%s"; else echo "$2" >> "%s"; fi\n'
                    % (self.clients, self.sent))
        os.chmod(fake, 0o755)
        self.set_windows([])
        self.sb.env["SFL_HYPRCTL"] = fake
        os.environ["SFL_HYPRCTL"] = fake
        self.addCleanup(os.environ.pop, "SFL_HYPRCTL", None)

    def set_windows(self, wins):
        with open(self.clients, "w") as f:
            json.dump(wins, f)

    def fake_folio(self, *paths, title=None, ws=8):
        """Un «Folio» que vigila esas carpetas, con una ventana llamada como la última."""
        p = subprocess.Popen(["python3", "-I", "-c", WATCHER, self.events] + list(paths),
                             stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.assertEqual(p.stdout.readline().strip(), "ready")
        p.stdout.close()
        win = {"class": "folio", "title": title or os.path.basename(paths[-1]), "pid": p.pid,
               "address": "0x%x" % (0xf0 + len(self.windows)), "workspace": {"id": ws}}
        self.windows.append(win)
        self.set_windows(self.windows)
        return win

    windows = None

    def setup_windows(self):
        self.windows = []

    def attribs(self, n=1):
        """Los vigilantes (por orden) que recibieron IN_ATTRIB."""
        for _ in range(30):
            got = []
            if os.path.exists(self.events):
                with open(self.events) as f:
                    got = [int(a) for a, m in (l.split() for l in f) if int(m, 16) & IN_ATTRIB]
            if len(got) >= n:
                return sorted(set(got))
            time.sleep(0.05)
        return sorted(set(got))

    def sent_lines(self):
        try:
            with open(self.sent) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def mk(self, rel):
        path = os.path.join(self.sb.home, rel)
        os.makedirs(path, exist_ok=True)
        return path

    # ---------------------------------------------------------------- piezas
    def test_watched_dirs_and_reload(self):
        self.setup_windows()
        root = self.mk("Diario")
        sub = self.mk("Diario/x/v")
        other = self.mk("Otra")
        self.fake_folio(root, other, sub)
        mode = os.stat(root).st_mode
        found = folio.watched_dirs(root)
        self.assertEqual(sorted(found), [root, sub])            # «Otra» no está dentro
        self.assertEqual(folio.reload(root), 1)                  # la ventana se llama «v»
        self.assertEqual(self.attribs(2), [0, 2])
        self.assertEqual(os.stat(root).st_mode, mode)            # nada cambia
        self.assertEqual([w["title"] for w in folio.watchers(sub)], ["v"])
        self.assertEqual(folio.watchers(root), [])               # «v» no se llama «Diario»

    def test_links_are_not_followed(self):
        """El chmod va a la carpeta vigilada, nunca a lo que apunte un enlace (revisión de #16080)."""
        self.setup_windows()
        root = self.mk("Diario")
        outside = self.mk("Otra")
        os.symlink(outside, os.path.join(root, "enlace"))
        self.fake_folio(outside)                                 # Folio vigila la de fuera
        before = os.stat(outside).st_ctime_ns
        time.sleep(0.02)
        self.assertEqual(folio.watched_dirs(root), {})           # el enlace no se recorre
        self.assertEqual(folio.reload(root), 0)
        self.assertFalse(folio.touch(os.path.join(root, "enlace")))
        self.assertEqual(os.stat(outside).st_ctime_ns, before)   # ni un chmod
        self.assertEqual(self.attribs(), [])

    def test_several_windows_in_one_process(self):
        """Dos ventanas de un mismo Folio que se llaman igual: no se sabe cuál muestra la carpeta,
        así que se recarga pero no se cierra ni se reabre ninguna."""
        self.setup_windows()
        root = self.mk("Diario")
        docs = self.mk("Diario/docs")
        win = self.fake_folio(docs)
        twin = dict(win, address="0x1ff")                        # otra «docs», de otro sitio
        self.windows.append(twin)
        self.set_windows(self.windows)
        self.assertEqual(sorted(folio.watched_dirs(root)), [docs])
        self.assertEqual(folio.reload(root), 0)                  # no se cuenta…
        self.assertEqual(self.attribs(), [0])                    # …pero relee
        self.assertEqual(folio.watchers(docs), [])
        file = os.path.join(self.sb.run, "folio-x.json")
        folio.note(file, root)
        self.assertEqual(folio.noted(file), [])                  # al montar no se reabre nada

    def test_no_windows_no_walk(self):
        self.setup_windows()
        self.assertEqual(folio.watched_dirs(self.mk("Diario")), {})
        self.assertEqual(folio.reload(self.mk("Diario")), 0)

    def test_reopen_quotes_path(self):
        self.setup_windows()
        path = self.mk("Mis ]] 'cosas' $(x)")
        win = self.fake_folio(path, ws=8)
        special = dict(win, address="0xab", workspace={"id": -98})
        self.assertEqual(folio.reopen([win, special], path), 1)
        close, run = self.sent_lines()
        self.assertEqual(close, 'hl.dsp.window.close({ window = "address:%s" })' % win["address"])
        self.assertTrue(run.startswith("hl.dsp.exec_cmd([=[[workspace 8 silent] "), run)
        cmd = run[len("hl.dsp.exec_cmd([=["):-len("]=])")]
        out = subprocess.run(["sh", "-c", "printf '%s\\n' " + cmd.split("] ", 1)[1].split(" ", 1)[1]],
                             capture_output=True, text=True).stdout
        self.assertEqual(out, path + "\n")                       # el shell recibe la ruta tal cual

    def test_note_and_noted(self):
        self.setup_windows()
        root = self.mk("Diario")
        win = self.fake_folio(root)
        file = os.path.join(self.sb.run, "folio-x.json")
        folio.note(file, root)
        with open(file) as f:
            self.assertNotIn("Diario", f.read())                 # sin nombres
        self.assertEqual(os.stat(file).st_mode & 0o777, 0o600)
        self.assertEqual([w["address"] for w in folio.noted(file)], [win["address"]])
        self.assertFalse(os.path.exists(file))
        folio.note(file, root)
        self.set_windows([dict(win, title="Home")])              # se fue a otra carpeta
        self.assertEqual(folio.noted(file), [])

    # ---------------------------------------------------------------- en el auxiliar
    def test_hide_lock_and_unlock(self):
        """«Esconder»: Folio sigue a la carpeta movida; se le avisa al bloquear y al desbloquear."""
        self.setup_windows()
        path = os.path.join(self.sb.home, "Diario")
        os.makedirs(os.path.join(path, "x"))
        fid = self.sb.helper("init", stdin=KEY + "\n" + json.dumps({"path": path, "type": "hide", "mode": "visible"})
                             + "\n")["data"]["id"]
        r = self.sb.helper("unlock", fid, stdin=KEY + "\n")["data"]
        self.assertFalse(r["shown"])
        self.fake_folio(path, os.path.join(path, "x"))           # ventana en Diario/x
        self.assertTrue(self.sb.helper("lock", fid)["data"]["wasOpen"])
        self.assertEqual(self.attribs(2), [0, 1])                # las dos releen: ya no hay nada
        # Otra ventana entra en la carpeta vacía del modo visible: al desbloquear se reabre.
        empty = self.fake_folio(path)
        open(self.events, "w").close()                           # el vigilante sigue añadiendo
        r = self.sb.helper("unlock", fid, stdin=KEY + "\n")["data"]
        self.assertTrue(r["shown"])
        self.assertEqual(self.attribs(2), [0, 1])                # la primera, en su sitio
        self.assertIn('hl.dsp.window.close({ window = "address:%s" })' % empty["address"], self.sent_lines())
        self.assertEqual(sum("exec_cmd" in l for l in self.sent_lines()), 1)

    def test_encrypt_lock_and_unlock(self):
        """Cifrada: al desmontar Folio deja de vigilar; la ventana se apunta y se reabre."""
        self.setup_windows()
        path = self.sb.add_folder(rel="Diario")
        self.sb.helper("unlock", FID_ENC, stdin=KEY + "\n")
        os.makedirs(os.path.join(path, "x"))
        win = self.fake_folio(os.path.join(path, "x"))
        self.sb.helper("lock", FID_ENC)
        self.assertTrue(os.path.exists(os.path.join(self.sb.run, "super-folder-lock", "folio-%s.json" % FID_ENC)))
        r = self.sb.helper("unlock", FID_ENC, stdin=KEY + "\n")["data"]
        self.assertTrue(r["shown"])
        self.assertIn('hl.dsp.window.close({ window = "address:%s" })' % win["address"], self.sent_lines())
        self.assertFalse(os.path.exists(os.path.join(self.sb.run, "super-folder-lock", "folio-%s.json" % FID_ENC)))
        self.sb.helper("lock", FID_ENC)


    def test_encrypt_visible_window_on_empty_folder(self):
        """Cifrada visible: la ventana abierta en la carpeta vacía vigila la de debajo del
        montaje; se recarga en su sitio al montar y al desmontar, sin reabrirla."""
        self.setup_windows()
        path = self.sb.add_folder(rel="Diario")
        reg_path = os.path.join(self.sb.data, "folders.sfldb")
        with open(reg_path) as f:
            head, _, body = f.read().partition("\n")
        reg = json.loads(body)
        reg["folders"][FID_ENC]["mode"] = "visible"
        with open(reg_path, "w") as f:
            f.write(head + "\n" + json.dumps(reg))
        os.makedirs(path)
        self.fake_folio(path)
        r = self.sb.helper("unlock", FID_ENC, stdin=KEY + "\n")["data"]
        self.assertTrue(r["shown"])
        self.assertEqual(self.attribs(1), [0])
        self.assertNotIn("exec_cmd", "".join(self.sent_lines()))
        open(self.events, "w").close()
        self.sb.helper("lock", FID_ENC)
        self.assertEqual(self.attribs(1), [0])                   # relee: vacía otra vez


from test_folderlock import FID as FID_ENC  # noqa: E402

if __name__ == "__main__":
    unittest.main(verbosity=1)
