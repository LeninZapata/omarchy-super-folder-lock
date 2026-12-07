// Settings.js + reglas de Core.js (puros).
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';

const dir = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const load = (f) => { const ctx = { module: { exports: {} } }; vm.runInNewContext(fs.readFileSync(path.join(dir, f), 'utf8').replace('.pragma library', ''), ctx); return ctx.module.exports; };
const S = load('Settings.js');
const C = load('Core.js');
const plain = (o) => JSON.parse(JSON.stringify(o));

// normalizar: defectos, rangos, claves desconocidas
assert.deepEqual(plain(S.normalize(null)), plain(S.defaults()));
let s = S.normalize({ showBarIcon: false, defaults: { idleLock: "off", idleSeconds: 30, workspaceLock: "maybe", x: 1 }, junk: 1 });
assert.equal(s.showBarIcon, false);
assert.equal(s.defaults.idleLock, "off");
assert.equal(s.defaults.idleSeconds, 600);       // 30 fuera de rango
assert.equal(s.defaults.workspaceLock, "on");    // valor desconocido → defecto
assert.equal(s.junk, undefined);

// regla efectiva: inherit → defecto; on/off propios mandan
const d = S.defaults();
let e = S.effective(d, { idleLock: "inherit", idleSeconds: null, workspaceLock: "off" });
assert.deepEqual(plain(e), { idleLock: true, workspaceLock: false, screenLock: true, openInFileManager: true, maxOpenLock: false, closeApps: false, idleSwitch: false, idleSeconds: 600, maxOpenSeconds: 3600, closeAppsSeconds: 1800, idleSwitchSeconds: 300, idleSwitchWorkspace: 1 });
e = S.effective(S.withDefault(d, "idleLock", "off"), { idleLock: "on", idleSeconds: 120 });
assert.equal(e.idleLock, true); assert.equal(e.idleSeconds, 120);
assert.equal(S.effective(S.withDefault(d, "idleLock", "off"), {}).idleLock, false);

// reglas de cierre
const eff = (r) => S.effective(d, r);
const open = {
  a: { workspaceId: 1, rules: {} },                                  // todo por defecto (on, 600 s)
  b: { workspaceId: 2, rules: { workspaceLock: "off", idleSeconds: 120 } },
  c: { workspaceId: 1, rules: { idleLock: "off", screenLock: "off" } },
};
assert.deepEqual(plain(C.lockOnWorkspace(open, eff, 1)), []);          // sigo en el 1; b no tiene la regla
assert.deepEqual(plain(C.lockOnWorkspace(open, eff, 5)), ['a', 'c']);
assert.deepEqual(plain(C.idleTargets(open, eff)), [120, 600]);
assert.deepEqual(plain(C.idleDue(open, eff, 119000)), []);
assert.deepEqual(plain(C.idleDue(open, eff, 120000)), ['b']);
assert.deepEqual(plain(C.idleDue(open, eff, 600000)), ['a', 'b']);
assert.deepEqual(plain(C.lockOnScreen(open, eff)), ['a', 'b']);
assert.deepEqual(plain(C.idleTargets({}, eff)), []);
// cuenta atrás: sin inactividad no hay; quietos desde hace 100 s con plazo 600 → 500
assert.equal(C.closeIn(open.a, eff, 1000000, 0), -1);
assert.equal(C.closeIn(open.a, eff, 1000000, 900000), 500);
assert.equal(C.closeIn(open.c, eff, 1000000, 900000), -1);   // c no tiene inactividad
// tiempo máximo abierta + posponer
const mo = { workspaceId: 1, openedAt: 0, rules: { maxOpenLock: "on", maxOpenSeconds: 300 } };
assert.deepEqual(plain(C.maxOpenDue({ m: mo }, eff, 299000)), []);
assert.deepEqual(plain(C.maxOpenDue({ m: mo }, eff, 300000)), ['m']);
assert.deepEqual(plain(C.maxOpenDue({ m: Object.assign({}, mo, { extraMs: 900000 }) }, eff, 300000)), []);
assert.equal(C.closeIn(mo, eff, 100000, 0), 200);
assert.equal(C.closeIn(mo, eff, 100000, 90000), 200);        // inactividad 600 s más lejana: manda el máximo
assert.equal(C.anyMaxOpen(open, eff), false);
assert.equal(C.anyMaxOpen({ m: mo }, eff), true);
assert.equal(S.effective(d, { maxOpenLock: "on", maxOpenSeconds: 100 }).maxOpenSeconds, 3600); // < 300 → defecto
// cerrar lo abierto: apagado por defecto, 30 min listos; la carpeta manda sobre el general
assert.equal(d.defaults.closeApps, "off"); assert.equal(d.defaults.closeAppsSeconds, 1800);
assert.deepEqual([S.effective(d, { closeApps: "on" }).closeApps, S.effective(d, { closeApps: "on" }).closeAppsSeconds], [true, 1800]);
assert.equal(S.effective(d, { closeApps: "on", closeAppsSeconds: 30 }).closeAppsSeconds, 1800);   // < 60 → defecto
assert.equal(S.effective(S.withDefault(d, "closeApps", "on"), { closeApps: "off" }).closeApps, false);
assert.equal(S.normalize({ defaults: { closeApps: "on", closeAppsSeconds: 600 } }).defaults.closeAppsSeconds, 600);
// puerta
assert.equal(C.gateExpired(0, 1e6, 120), false);
assert.equal(C.gateExpired(1e6, 1e6 + 119000, 120), false);
assert.equal(C.gateExpired(1e6, 1e6 + 120000, 120), true);
assert.equal(S.normalize({ gateTimeoutSeconds: 10 }).gateTimeoutSeconds, 120);
assert.equal(S.normalize({ gateTimeoutSeconds: 60 }).gateTimeoutSeconds, 60);
// ⚙ completo
let k = S.normalize({ showOpenDot: true, notifyAutoLock: "yes", hideOnShare: true, openShortcut: "SUPER + CTRL + K" });
assert.equal(k.showOpenDot, true); assert.equal(k.notifyAutoLock, false); assert.equal(k.hideOnShare, true);
assert.equal(k.openShortcut, "SUPER + CTRL + K");
assert.equal(S.normalize({ openShortcut: "SUPER + K; rm -rf" }).openShortcut, "");
assert.equal(S.withDefault(d, "notifyAutoLock", true).notifyAutoLock, true);
assert.equal(S.withDefault(d, "openShortcut", "SUPER + ALT + L").openShortcut, "SUPER + ALT + L");
// sin actividad → otro workspace (2026-12-07): apagada, 5 min, al 1; rangos 60…7200 s y 1…10
assert.equal(d.defaults.idleSwitch, "off"); assert.equal(d.defaults.idleSwitchSeconds, 300); assert.equal(d.defaults.idleSwitchWorkspace, 1);
e = S.effective(d, { idleSwitch: "on", idleSwitchSeconds: 600, idleSwitchWorkspace: 4 });
assert.deepEqual([e.idleSwitch, e.idleSwitchSeconds, e.idleSwitchWorkspace], [true, 600, 4]);
e = S.effective(d, { idleSwitch: "on", idleSwitchSeconds: 30, idleSwitchWorkspace: 11 });
assert.deepEqual([e.idleSwitchSeconds, e.idleSwitchWorkspace], [300, 1]);   // fuera de rango → defecto
assert.equal(S.normalize({ defaults: { idleSwitch: "on", idleSwitchWorkspace: 0, idleSwitchSeconds: 7200 } }).defaults.idleSwitchWorkspace, 1);
assert.equal(S.withDefault(d, "idleSwitchWorkspace", 9).defaults.idleSwitchWorkspace, 9);
assert.equal(S.effective(S.withDefault(d, "idleSwitch", "on"), {}).idleSwitch, true);

const effOf = (rules) => S.effective(d, rules);
const openSw = {
  a: { workspaceId: 3, rules: { idleSwitch: "on", idleSwitchSeconds: 600, idleSwitchWorkspace: 1 } },
  b: { workspaceId: 5, rules: { idleSwitch: "on", idleSwitchSeconds: 120, idleSwitchWorkspace: 2 } },
  c: { workspaceId: 3, rules: { idleSwitch: "off" } },
  d: { workspaceId: 1, rules: { idleSwitch: "on", idleSwitchWorkspace: 1 } },   // ya está en el destino
};
let plan = C.switchPlan(openSw, effOf);
assert.deepEqual(plain(plan), [{ ws: 5, ms: 120000, target: 2 }, { ws: 3, ms: 600000, target: 1 }]);
let rs = C.switchDue(plan, 60000, 3);                 // aún nada
assert.equal(rs.target, 0); assert.equal(rs.plan.length, 2);
rs = C.switchDue(plan, 130000, 3);                    // cumple la del 5, pero estamos en el 3: se descarta
assert.equal(rs.target, 0); assert.deepEqual(plain(rs.plan), [{ ws: 3, ms: 600000, target: 1 }]);
rs = C.switchDue(rs.plan, 600000, 3);                  // cumple la del 3 estando en el 3 → al 1
assert.equal(rs.target, 1); assert.equal(rs.plan.length, 0);
rs = C.switchDue([{ ws: 3, ms: 1000, target: 5 }, { ws: 5, ms: 1000, target: 7 }], 5000, 3);
assert.equal(rs.target, 7);                           // encadenadas: del 3 al 5 y del 5 al 7
assert.equal(C.switchPlan({}, effOf).length, 0);
console.log('settings ok');
