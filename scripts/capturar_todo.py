#!/usr/bin/env python3
"""
Entra en cada partido jugado de la liga, captura su jugada a jugada y pasa al siguiente. No hacen falta los Excel:
los partidos nuevos salen del calendario (data/calendario.csv) y su estadística, del propio jugada a jugada.

Uso (desde la carpeta del repositorio, con BlueStacks abierto):
    1. En la app Afición FBM, deja abierta la pantalla Villalba > PARTIDOS > Por jornadas.
    2. Ejecuta:  caffeinate -dims python3 -u scripts/capturar_todo.py
       (caffeinate impide que el Mac se duerma mientras dura; deja el Mac enchufado y con la tapa abierta)

- Se salta los partidos que ya estén capturados y cuadren con su Excel; se puede parar (Ctrl+C) y relanzar.
- Si un partido no cuadra, lo repite una vez.
- Al terminar actualiza solo los datos de la web (data/liga.json).
- Todo lo que hace queda en jugadas/noche_log.txt; si se pierde en alguna pantalla, la guarda en jugadas/errores/.
- Opcional: solo algunas jornadas:  python3 -u scripts/capturar_todo.py 8 7 6
"""
import glob, json, os, re, subprocess, sys, time, unicodedata, xml.etree.ElementTree as ET
from statistics import median

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import jugadas as J  # noqa: E402
import anuncio  # noqa: E402

os.chdir(ROOT)
LOG = os.path.join("jugadas", "noche_log.txt")
ERR = os.path.join("jugadas", "errores")
os.makedirs(ERR, exist_ok=True)


def log(*a):
    msg = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    print(msg, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(msg + "\n")


# ---------------- adb ----------------
DEV = None


def sh(args, timeout=60):
    try:
        return subprocess.run(args, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 1, b"", b"timeout")


def ensure():
    global DEV
    if DEV and sh(["adb", "-s", DEV, "get-state"], 15).stdout.strip() == b"device":
        return True
    if sh(["adb", "start-server"], 30).returncode != 0:
        sh(["killall", "adb"]); time.sleep(1); sh(["adb", "start-server"], 30)
    def devs():
        out = sh(["adb", "devices"], 15).stdout.decode(errors="ignore").splitlines()[1:]
        return [l.split()[0] for l in out if l.strip().endswith("device")]
    d = devs()
    if not d:
        sh(["adb", "connect", "127.0.0.1:5555"], 15); time.sleep(1); d = devs()
    DEV = next((x for x in d if x.startswith("emulator-")), d[0] if d else None)
    return DEV is not None


def adb(*args, timeout=60):
    if not ensure():
        return subprocess.CompletedProcess(args, 1, b"", b"sin dispositivo")
    return sh(["adb", "-s", DEV] + [str(a) for a in args], timeout)


def tap(x, y):
    adb("shell", "input", "tap", int(x), int(y))


def back():
    adb("shell", "input", "keyevent", "4")


def swipe(x1, y1, x2, y2, ms=400):
    adb("shell", "input", "swipe", int(x1), int(y1), int(x2), int(y2), int(ms))


def dump_raw():
    for _ in range(6):
        out = adb("exec-out", "uiautomator", "dump", "/dev/tty", timeout=40).stdout.decode("utf-8", errors="ignore")
        out = re.sub(r"UI hierc*h*ary dumped to.*", "", out)
        if "</hierarchy>" in out:
            return out[out.find("<?xml") if "<?xml" in out else 0:]
        adb("shell", "rm", "-f", "/sdcard/fbm_nav.xml")   # nunca leer una pantalla vieja
        r = adb("shell", "uiautomator", "dump", "/sdcard/fbm_nav.xml", timeout=40)
        if b"dumped to" in (r.stdout + r.stderr):
            out = adb("exec-out", "cat", "/sdcard/fbm_nav.xml").stdout.decode("utf-8", errors="ignore")
            if "</hierarchy>" in out:
                return out
        time.sleep(1.5)
    return ""


def screen():
    raw = dump_raw()
    nodes = []
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return [], raw
    for n in root.iter("node"):
        b = list(map(int, re.findall(r"-?\d+", n.get("bounds", "[0,0][0,0]"))))
        if len(b) != 4:
            continue
        nodes.append(dict(t=(n.get("text") or "").strip(), d=(n.get("content-desc") or "").strip(),
                          x1=b[0], y1=b[1], x2=b[2], y2=b[3], cx=(b[0] + b[2]) / 2, cy=(b[1] + b[3]) / 2,
                          click=n.get("clickable") == "true", scroll=n.get("scrollable") == "true"))
    return nodes, raw


def save_err(raw, name):
    p = os.path.join(ERR, time.strftime("%Y%m%d_%H%M%S_") + re.sub(r"[^A-Za-z0-9]+", "_", name) + ".xml")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(raw)
    return p


# ---------------- liga y equipos ----------------
LIGA = json.load(open(os.path.join("data", "liga.json"), encoding="utf-8"))
key = lambda s: re.sub(r"[^A-Z0-9]", "", J.plain(s))
TEAMK = [(key(t[0]), key(t[1])) for t in LIGA["teams"]]


def team_of(text):
    n = key(text)
    if len(n) < 4:
        return None
    for i, (s, f) in enumerate(TEAMK):
        if n == f or n == s or (len(f) >= 6 and f in n):
            return i
    return None


def team_nodes(nodes):
    out = []
    for n in nodes:
        t = team_of(n["t"]) if n["t"] else None
        if t is not None:
            out.append((t, n))
    return out


def find_game(nodes, h, a):
    """Busca en pantalla la fila del partido h-a; devuelve el punto donde tocar o None."""
    tn = team_nodes(nodes)
    hs = [n for t, n in tn if t == h and n["y1"] > 300]
    as_ = [n for t, n in tn if t == a and n["y1"] > 300]
    best = None
    for x in hs:
        for y in as_:
            d = abs(x["cy"] - y["cy"]) + abs(x["cx"] - y["cx"]) / 3
            if d < 260 and (best is None or d < best[0]):
                best = (d, x, y)
    if not best:
        return None
    _, x, y = best
    return ((min(x["x1"], y["x1"]) + max(x["x2"], y["x2"])) / 2, (x["cy"] + y["cy"]) / 2)


def in_game(nodes, h, a):
    head = [n for n in nodes if 230 < n["y1"] < 450]
    ids = {team_of(n["t"]) for n in head if n["t"]}
    return h in ids and a in ids


def has_live(nodes):
    """Lista de jugadas a la vista (o los avisos de final/inicio, que a veces se repiten varias veces arriba)."""
    banners = ("FINAL DEL PARTIDO", "FINAL DEL PERIODO", "INICIO DEL PERIODO", "END OF MATCH", "END OF PERIOD", "START OF PERIOD")
    return any(J.RX_T.search(n["t"]) or any(b in J.plain(n["t"]) for b in banners) for n in nodes)


def tab_live(nodes):
    return next((n for n in nodes if J.plain(n["t"]) in ("EN VIVO", "LIVE", "EN DIRECTO")), None)


def on_standings(nodes):
    """Pestaña CLASIFICACIÓN del equipo (se abre sola al reabrir la app): tiene equipos, pero no es la lista de partidos."""
    txt = {J.plain(n["t"]) for n in nodes if n["t"]}
    return not jornada_labels(nodes) and (txt >= {"EQUIPO", "PJ", "PG"} or txt >= {"TEAM", "PJ", "PG"})


def on_list(nodes):
    """Lista de partidos de la app (Equipo > PARTIDOS > Por jornadas): no tiene la pestaña EN VIVO."""
    if tab_live(nodes) or on_standings(nodes):
        return False
    txt = {J.plain(n["t"]) for n in nodes if n["t"]}
    if not jornada_labels(nodes) and not (txt & {"TERMINADO", "FINISHED"}) and len(team_nodes(nodes)) < 2:
        return False
    return (bool(jornada_labels(nodes)) or bool(txt & {"TERMINADO", "FINISHED", "POR JORNADAS", "BY ROUNDS"})
            or len(team_nodes(nodes)) >= 2)


def jornada_labels(nodes):
    out = []
    for n in nodes:
        m = re.search(r"\b(?:JORNADA|ROUND|J)\.?\s*(\d{1,2})\b", J.plain(n["t"] or n["d"]))
        if m:
            out.append((int(m.group(1)), n))
    return out


# ---------------- si BlueStacks se sale de la app ----------------
APP = "com.indalweb.aficionFBM"


def pkg_of(raw):
    pk = re.findall(r'package="([^"]+)"', raw or "")
    return max(set(pk), key=pk.count) if pk else ""


def find_text(nodes, *words):
    for n in nodes:
        t = J.plain(n["t"] or n["d"])
        if t and any(t == w or t.startswith(w) for w in words) and n["y1"] > 140:
            return n
    return None


def relaunch():
    """La app se ha cerrado (o BlueStacks está en su escritorio): abrirla otra vez y volver a Villalba > Partidos."""
    log("  BlueStacks ha salido de la app; la vuelvo a abrir.")
    adb("shell", "monkey", "-p", APP, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(8)
    for paso in range(8):
        nodes, raw = screen()
        if pkg_of(raw) != APP:
            adb("shell", "monkey", "-p", APP, "-c", "android.intent.category.LAUNCHER", "1"); time.sleep(6); continue
        if on_list(nodes):
            log("  De vuelta en la lista de partidos.")
            return True
        p = anuncio.close_point(raw)
        if p:
            tap(*p); time.sleep(2.5); continue
        n = find_text(nodes, "PARTIDOS", "MATCHES")
        if n and find_text(nodes, "CLASIFICACION", "STANDINGS"):
            tap(n["cx"], n["cy"]); time.sleep(3); continue
        n = find_text(nodes, "VILLALBA GILMAR", "UNION BALONCESTO VILLALBA")
        if n:
            tap(n["cx"], n["cy"]); time.sleep(4); continue
        time.sleep(3)
    nodes, raw = screen()
    log("  No consigo llegar a la lista de partidos al reabrir la app. Pantalla guardada en", save_err(raw, "reabrir_app"))
    return False


# ---------------- anuncios ----------------
def clear_ads(max_wait=30):
    """Si hay un anuncio delante (ni lista ni partido), lo cierra. Devuelve la pantalla ya limpia."""
    t0, backed, seen, scrolls, relaunched = time.time(), False, False, 0, 0
    while True:
        nodes, raw = screen()
        if tab_live(nodes) or on_list(nodes):
            if seen:
                log("  Anuncio cerrado.")
            return nodes, raw
        if on_standings(nodes):
            n = find_text(nodes, "PARTIDOS", "MATCHES")
            if n and time.time() - t0 < max_wait:
                tap(n["cx"], n["cy"]); time.sleep(3); continue
        pk = pkg_of(raw)
        if raw and pk and pk != APP and "launcher" in pk.lower():
            # en el escritorio de BlueStacks: nada de deslizar ni pulsar atrás, reabrir la app
            if relaunched >= 2:
                log("  La app no se queda abierta. Pantalla guardada en", save_err(raw, "app_cerrada"))
                return nodes, raw
            relaunched += 1
            relaunch(); t0 = time.time(); continue
        if find_text(nodes, "POR JORNADAS", "BY ROUNDS", "FILTRO", "FILTER"):
            time.sleep(2); 
            if time.time() - t0 < max_wait: continue   # la lista está cargando: esperar, nunca pulsar atrás aquí
        seen = True
        p = anuncio.close_point(raw)
        if p:
            tap(*p); time.sleep(2.5)
            continue
        if time.time() - t0 > 6 and scrolls < 5:
            swipe(540, 1500, 540, 600, 400); scrolls += 1; time.sleep(1.5)   # algunos anuncios tienen la X abajo
            continue
        if time.time() - t0 > 12 and not backed:
            back(); backed = True; time.sleep(2.5)   # sin botón visible: atrás una vez
            continue
        if time.time() - t0 > max_wait:
            log("  Hay algo delante que no sé cerrar. Pantalla guardada en", save_err(raw, "anuncio"))
            return nodes, raw
        time.sleep(3)   # cuenta atrás del anuncio


# ---------------- navegación ----------------
def back_to_list():
    """Vuelve atrás solo mientras esté dentro de un partido (para no salirse nunca de la lista)."""
    for _ in range(4):
        nodes, raw = clear_ads()
        if on_list(nodes):
            return nodes
        if tab_live(nodes) or any(J.plain(n["t"]) in ("MAPA DE TIRO", "ESTADISTICAS", "SHOT CHART", "STATISTICS", "COMPARATIVA", "COMPARISON") for n in nodes):
            back(); time.sleep(2.5)
            continue
        log("  Pantalla desconocida; la guardo y pulso atrás una vez:", save_err(raw, "pantalla_desconocida"))
        back(); time.sleep(2.5)
    nodes, raw = screen()
    if not on_list(nodes):
        log("  No consigo volver a la lista de partidos. Pantalla guardada en", save_err(raw, "no_vuelvo_a_la_lista"))
    return nodes


def scroll_page_top():
    for _ in range(6):
        nodes, _ = clear_ads()
        if jornada_labels(nodes):
            return nodes
        swipe(540, 700, 540, 1600, 300); time.sleep(1.2)
    return screen()[0]


def goto_jornada(j, games_j):
    """Pulsa la pestaña JORNADA j (desliza la fila de jornadas si no se ve)."""
    for attempt in range(12):
        nodes = scroll_page_top()
        labels = jornada_labels(nodes)
        if not labels:
            break
        exact = [n for num, n in labels if num == j]
        if exact:
            n = exact[0]
            x = min(max(n["cx"], 60), 1020)
            tap(x, n["cy"]); time.sleep(3)
            return True
        nums = [num for num, _ in labels]
        yrow = median(n["cy"] for _, n in labels)
        if min(nums) > j:
            swipe(200, yrow, 900, yrow, 350)   # ver jornadas anteriores
        else:
            swipe(900, yrow, 200, yrow, 350)   # ver jornadas posteriores
        time.sleep(1.5)
    nodes, raw = screen()
    log(f"  No encuentro la pestaña de la jornada {j}. Pantalla guardada en", save_err(raw, f"jornada_{j}"))
    return False


def open_game(g, need_finished=False):
    """Busca la tarjeta del partido bajando por la lista de la jornada, entra y abre EN VIVO.
    Devuelve True, False o "nojugado" (si need_finished y la tarjeta no pone Terminado)."""
    h, a = g[2], g[3]
    for attempt in range(18):
        nodes, raw = clear_ads()
        pt = find_game(nodes, h, a)
        if pt and need_finished and not card_finished(nodes, pt):
            if pt[1] >= 1295 or attempt >= 12:   # la etiqueta de estado (encima de los nombres) está a la vista y no pone Terminado
                return "nojugado"
            swipe(540, 1200, 540, 1420, 450); time.sleep(1.3)   # bajar un poco la lista para ver la etiqueta
            continue
        if pt:
            tap(*pt); time.sleep(4)
            nodes, raw = clear_ads()
            t = tab_live(nodes)
            if t and not has_live(nodes):
                tap(t["cx"], t["cy"]); time.sleep(3)
                nodes, raw = screen()
            if in_game(nodes, h, a) and has_live(nodes):
                return True
            if tab_live(nodes):
                log("  He entrado pero no veo el jugada a jugada. Pantalla guardada en", save_err(raw, "sin_en_vivo"))
                back_to_list()
                return False
            back_to_list()
            continue
        # no está a la vista: bajar por la lista; si llega abajo, volver arriba
        if attempt < 9:
            swipe(540, 1550, 540, 1050, 450)
        else:
            swipe(540, 1050, 540, 1550, 450)
        time.sleep(1.3)
    nodes, raw = screen()
    save_err(raw, f"no_encuentro_{h}_{a}")
    return False


def capture():
    try:
        p = subprocess.run(["bash", "scripts/capturar_partido.sh"], capture_output=True, timeout=45 * 60)
        out = p.stdout.decode("utf-8", errors="ignore")
    except subprocess.TimeoutExpired:
        return None, "la captura ha tardado demasiado"
    m = re.search(r"Hecho: (\d+) pantallas en (\S+)", out)
    if not m:
        return None, out.strip().splitlines()[-1] if out.strip() else "sin salida"
    return m.group(2), f"{m.group(1)} pantallas"


def card_finished(nodes, pt):
    """¿La tarjeta del partido (la que se va a pulsar en pt) pone Terminado?"""
    for n in nodes:
        if J.plain(n["t"] or n["d"]) in ("TERMINADO", "FINISHED", "FINALIZADO") and -240 <= n["cy"] - pt[1] <= -80:
            return True
    return False


def done_games():
    """Parejas (local, visitante) que ya tienen una captura correcta."""
    ok = set()
    for f in glob.glob(os.path.join("data", "jugadas", "*.json")):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        h, a = J.team_id(d["home"], LIGA), J.team_id(d["away"], LIGA)
        if h is not None and a is not None and d.get("ok"):
            ok.add((h, a))
    return ok


def candidates():
    """Partidos a capturar: los que ya están en los datos y los del calendario con fecha pasada (tengan Excel o no)."""
    hoy = time.strftime("%Y%m%d")
    iso = lambda f: f[6:10] + f[3:5] + f[0:2]
    out = [dict(j=g[0], h=g[2], a=g[3], nuevo=False) for g in LIGA["games"]]
    out += [dict(j=f[0], h=f[1], a=f[2], nuevo=True) for f in LIGA.get("fut", []) if iso(f[3]) < hoy]
    return out


def main():
    only = {int(x) for x in sys.argv[1:] if x.isdigit()}
    J.main(liga=LIGA, quiet=True)  # procesa capturas anteriores
    done = done_games()
    games = [g for g in candidates() if not only or g["j"] in only]
    pend = [g for g in games if (g["h"], g["a"]) not in done]
    log(f"=== Captura: {len(pend)} partidos pendientes de {len(games)} ({len(games) - len(pend)} ya capturados y correctos) ===")
    if not pend:
        log("No hay nada nuevo que capturar.")
        return
    if not ensure():
        log("No encuentro BlueStacks. ¿Está abierto y con Android Debug Bridge activado?")
        return
    nodes, raw = screen()
    if pkg_of(raw) and pkg_of(raw) != APP:
        relaunch()
    nodes, raw = clear_ads()
    save_err(raw, "pantalla_inicial")
    if not team_nodes(nodes):
        log("No veo equipos en la pantalla. Deja abierta en la app la lista de partidos de una jornada y vuelve a lanzarlo.")
        return
    stats = dict(ok=0, dif=0, fallo=0, nojugado=0)
    for j in sorted({g["j"] for g in pend}, reverse=True):
        gj = [g for g in pend if g["j"] == j]
        log(f"--- Jornada {j}: {len(gj)} partidos ---")
        back_to_list()
        if not goto_jornada(j, gj):
            stats["fallo"] += len(gj)
            continue
        for G in gj:
            g = [G["j"], "", G["h"], G["a"]]
            name = f"{LIGA['teams'][G['h']][0]} - {LIGA['teams'][G['a']][0]}"
            result = None
            for intento in (1, 2):
                back_to_list()
                r = open_game(g, G["nuevo"])
                if not r:
                    r = goto_jornada(j, [g]) and open_game(g, G["nuevo"])
                if r == "nojugado":
                    log(f"  {name}: la app todavía no lo da por terminado; se salta.")
                    result = "nojugado"
                    break
                if not r:
                    log(f"  {name}: no lo encuentro en la lista.")
                    break
                t0 = time.time()
                folder, info = capture()
                back_to_list()
                if not folder:
                    log(f"  {name}: la captura ha fallado ({info}).")
                    continue
                data, rep = J.process_folder(folder, LIGA)
                mins = (time.time() - t0) / 60
                result = bool(data.get("ok")) if data else False
                con = "el Excel" if data and data.get("game") is not None else "el marcador de la app"
                log(f"  {name}: {info} en {mins:.1f} min. " + (f"Cuadra con {con}." if result else "NO cuadra del todo:"))
                if not result:
                    for line in rep.splitlines()[1:]:
                        log("    " + line.strip())
                if result:
                    break
                if intento == 1:
                    log("  Lo repito una vez.")
                    goto_jornada(j, [g])
            stats["nojugado" if result == "nojugado" else "ok" if result else ("dif" if result is False else "fallo")] += 1
    log(f"=== Fin: {stats['ok']} partidos correctos, {stats['dif']} con alguna diferencia, {stats['fallo']} sin capturar, {stats['nojugado']} sin jugar ===")
    # meter lo capturado en los datos de la web
    p = subprocess.run([sys.executable, os.path.join("scripts", "actualizar_datos.py")], capture_output=True)
    out = p.stdout.decode("utf-8", errors="ignore")
    if p.returncode == 0:
        for line in out.splitlines():
            if line.startswith(("OK:", "AVISO", "Capturas incompletas")) or "sin Excel" in line:
                log(line)
        log("Datos de la web actualizados. Revisa la web en local o súbelo con git.")
    else:
        log("No he podido actualizar los datos de la web; dile a Claude «ya está» y lo hace él.")
        log(p.stderr.decode("utf-8", errors="ignore").strip().splitlines()[-1] if p.stderr else "")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("Parado a mano. Al relanzarlo seguirá por donde iba.")
