"""
Convierte los Excel de estadísticas de partido (app Afición FBM) en data/liga.json.

Uso (desde la raíz del repositorio):
    pip install -r scripts/requirements.txt
    python scripts/actualizar_datos.py

- Mete los Excel nuevos en la carpeta excels/ (da igual el nombre; los repetidos se ignoran).
- Si la FBM mueve un partido de fecha, cambia la fecha en data/calendario.csv.
- Puesto y altura salen de data/plantillas.csv (sacado de la guía de la liga). Si ficha alguien nuevo,
  añádelo ahí con su equipo tal y como sale en los Excel.
"""
import glob, json, os, re, sys, unicodedata
from datetime import date
from difflib import SequenceMatcher
try:
    from openpyxl import load_workbook
except ImportError:  # solo hace falta para leer Excel nuevos
    load_workbook = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXCELS = os.path.join(ROOT, "excels")
CAL = os.path.join(ROOT, "data", "calendario.csv")
PLANT = os.path.join(ROOT, "data", "plantillas.csv")
OUT = os.path.join(ROOT, "data", "liga.json")
CACHE = os.path.join(ROOT, "data", "excel_cache.json")   # Excel ya leídos, para no depender de openpyxl cada vez
JUG = os.path.join(ROOT, "data", "jugadas")
VIDEOS = os.path.join(ROOT, "data", "videos.csv")   # enlace al vídeo de cada partido (se rellena a mano)
MI_EQUIPO = "VILLALBA GILMAR"

SHORT = {"MAJADAHONDA": "Majadahonda", "SANJORGE MADRID": "San Jorge", "ADC BOADILLA": "Boadilla",
         "SALTIUM ALCORCÓN BASKET": "Alcorcón", "C.B. GETAFE": "Getafe", "BASKET TORREJON": "Torrejón",
         "SAN VIATOR": "San Viator", "C.D. TAJAMAR": "Tajamar", "VILLALBA GILMAR": "Villalba",
         "BALONCESTO ALCALA": "Alcalá", "JANSEN BT": "Jansen", "UROS DE RIVAS": "Uros de Rivas"}
FULL = {"MAJADAHONDA": "Majadahonda", "SANJORGE MADRID": "San Jorge Madrid", "ADC BOADILLA": "ADC Boadilla",
        "SALTIUM ALCORCÓN BASKET": "Saltium Alcorcón Basket", "C.B. GETAFE": "C.B. Getafe",
        "BASKET TORREJON": "Basket Torrejón", "SAN VIATOR": "San Viator", "C.D. TAJAMAR": "C.D. Tajamar",
        "VILLALBA GILMAR": "Villalba Gilmar", "BALONCESTO ALCALA": "Baloncesto Alcalá", "JANSEN BT": "Jansen BT",
        "UROS DE RIVAS": "Uros de Rivas"}
TEAMS = list(SHORT)
TID = {t: i for i, t in enumerate(TEAMS)}
COLS = ["min", "pts", "t2m", "t2a", "t3m", "t3a", "tlm", "tla", "rd", "ro", "as", "rec", "per", "tap", "tr", "fc", "fr", "val"]
LOW = {"de", "del", "la", "las", "los", "y", "da", "di", "van", "von"}


def mmss(s):
    m, sec = str(s or "0:00").split(":")
    return round(int(m) + int(sec) / 60, 2)


def ai(s):
    a, i = str(s or "0/0").split("/")
    return int(a), int(i)


def num(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def title(s):
    s = re.sub(r"\s+", " ", str(s).strip()).lower()
    words = ["-".join(p if p in LOW else p[:1].upper() + p[1:] for p in w.split("-")) for w in s.split(" ")]
    return re.sub(r",\s*", ", ", " ".join(words))


def _toks(s):
    s = "".join(c for c in unicodedata.normalize("NFD", str(s).lower()) if unicodedata.category(c) != "Mn")
    return {w for w in re.findall(r"[a-z]+", s) if len(w) > 1 and w not in LOW}


def _score(a, b):
    """Palabras del nombre que coinciden (admite pequeñas erratas, p. ej. Tejeda/Tejada)."""
    tb = _toks(b)
    return sum(1 for x in _toks(a) if any(x == y or SequenceMatcher(None, x, y).ratio() >= 0.8 for y in tb))


def load_plantillas():
    """Devuelve {equipo: [(dorsal, nombre, altura, puesto), ...]} desde data/plantillas.csv."""
    out = {}
    if not os.path.exists(PLANT):
        return out
    with open(PLANT, encoding="utf-8") as fh:
        next(fh)
        for line in fh:
            if line.strip():
                eq, d, n, h, p = [x.strip() for x in line.strip().split(";")]
                out.setdefault(eq, []).append((d, n, float(h.replace(",", ".")) if h else None, p))
    return out


def find_ficha(plant, team, name, dorsal):
    best, bs = None, 0
    for f in plant.get(team, []):
        s = _score(name, f[1])
        if s > bs or (s == bs and best and f[0] == dorsal and best[0] != dorsal):
            best, bs = f, s
    if best and (bs >= 2 or (bs >= 1 and best[0] == dorsal)):
        return best
    return None


def parse_excel(path):
    wb = load_workbook(path, read_only=True, data_only=True)
    rows = [list(r) for r in wb.active.iter_rows(values_only=True)]
    title_row = next(str(r[0]) for r in rows if r and r[0] and str(r[0]).startswith("Estadísticas"))
    m = re.match(r"Estadísticas - (.+?) vs (.+?) - ", title_row)
    home, away = m.group(1).strip(), m.group(2).strip()
    cur, players, totals = None, [], {}
    for i, r in enumerate(rows):
        r = (r + [None] * 25)[:25]
        filled = [v for v in r if v not in (None, "")]
        nxt = [str(v) for v in (rows[i + 1] if i + 1 < len(rows) else []) if v]
        if len(filled) == 1 and r[0] and "TC 2P" in nxt:
            cur = str(r[0]).strip()
            continue
        if cur is None or r[1] in (None, "", "Nombre"):
            continue
        rec = {"team": cur, "num": str(r[0] or "").strip(), "name": str(r[1]).strip(), "min": mmss(r[2]), "pts": num(r[3])}
        rec["t2m"], rec["t2a"] = ai(r[4]); rec["t3m"], rec["t3a"] = ai(r[6]); rec["tlm"], rec["tla"] = ai(r[8])
        for k, c in [("rd", 10), ("ro", 11), ("as", 13), ("rec", 14), ("per", 15), ("tap", 16), ("tr", 17), ("fc", 18), ("fr", 19), ("val", 20), ("pm", 21)]:
            rec[k] = num(r[c])
        if rec["name"] == "TOTALES":
            totals[cur] = rec
        else:
            players.append(rec)
    return home, away, players, totals


def main():
    cal = {}
    with open(CAL, encoding="utf-8") as fh:
        next(fh)
        for line in fh:
            if line.strip():
                j, h, a, f = line.strip().split(";")
                cal[(h, a)] = (int(j), f)
    seen, avisos, parsed = set(), [], []
    cache = json.load(open(CACHE, encoding="utf-8")) if os.path.exists(CACHE) else {}
    new_cache, sin_leer = {}, []
    for f in sorted(glob.glob(os.path.join(EXCELS, "*.xlsx"))):
        k, size = os.path.basename(f), os.path.getsize(f)
        if k in cache and cache[k]["size"] == size:
            c = cache[k]
            home, away, players, totals = c["home"], c["away"], c["players"], c["totals"]
        elif load_workbook is None:
            sin_leer.append(k)
            continue
        else:
            home, away, players, totals = parse_excel(f)
        new_cache[k] = dict(size=size, home=home, away=away, players=players, totals=totals)
        for t in (home, away):
            if t not in TID:
                sys.exit(f"Equipo desconocido '{t}' en {os.path.basename(f)}. Añádelo a SHORT y FULL.")
        sig = (home, away)
        if sig in seen:
            continue
        seen.add(sig)
        if sig not in cal:
            avisos.append(f"{home} - {away} ({os.path.basename(f)}) no está en el calendario: se ignora.")
            continue
        parsed.append((home, away, players, totals))
    if new_cache != cache:
        with open(CACHE, "w", encoding="utf-8") as fh:
            json.dump(new_cache, fh, ensure_ascii=False, separators=(",", ":"))
    if sin_leer:
        avisos.append(f"{len(sin_leer)} Excel nuevos sin leer porque falta openpyxl (python3 -m pip install openpyxl): " + ", ".join(sin_leer))
    to_date = lambda s: tuple(int(x) for x in reversed(s.split("/")))

    def build(parsed):
        games, tg, names, nidx, pg = [], [], [], {}, []
        parsed = sorted(parsed, key=lambda x: (to_date(cal[(x[0], x[1])][1]), cal[(x[0], x[1])][0]))
        for gi, (home, away, players, totals) in enumerate(parsed):
            j, fecha = cal[(home, away)]
            games.append([j, fecha, TID[home], TID[away], totals[home]["pts"], totals[away]["pts"]])
            for t in (home, away):
                tg.append([gi, TID[t]] + [totals[t][c] for c in COLS])
            for p in players:
                if p["name"] == "NOMBRE":
                    continue
                if p["min"] == 0 and not any(p[c] for c in ("pts", "rd", "ro", "as", "fc")):
                    continue
                key = (p["team"], p["name"])
                if key not in nidx:
                    nidx[key] = len(names)
                    names.append([title(p["name"]), TID[p["team"]]])
                pg.append([gi, nidx[key], p["num"]] + [p[c] for c in COLS] + [p["pm"]])
        return games, tg, names, nidx, pg

    # jugada a jugada (capturas de scripts/capturar_todo.py): se comprueba con los Excel que haya...
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import jugadas
    games, tg, names, nidx, pg = build(parsed)
    liga0 = dict(teams=[[SHORT[t], FULL[t]] for t in TEAMS], games=games, tg=tg, players=names, pg=pg, cols=COLS)
    jugadas.main(liga=liga0)
    # ...y los partidos sin Excel salen del propio jugada a jugada
    sin_excel, malas = [], []
    for f in sorted(glob.glob(os.path.join(JUG, "*.json"))):
        d = json.load(open(f, encoding="utf-8"))
        th, ta = jugadas.team_id(d["home"], liga0), jugadas.team_id(d["away"], liga0)
        if th is None or ta is None:
            continue
        home, away = TEAMS[th], TEAMS[ta]
        if (home, away) in seen or (home, away) not in cal:
            continue
        if not d.get("ok"):
            malas.append(f"{SHORT[home]} - {SHORT[away]}")
            continue
        P, T, _ = jugadas.box_from_events(d["ev"])
        players = [dict(x, team=home if x["side"] == 0 else away) for x in P]
        parsed.append((home, away, players, {home: T[0], away: T[1]}))
        seen.add((home, away))
        sin_excel.append(f"{SHORT[home]} - {SHORT[away]}")
    games, tg, names, nidx, pg = build(parsed)
    # puesto y altura desde la guía (se emparejan por nombre; el dorsal ayuda a desempatar)
    plant, sin_ficha = load_plantillas(), []
    dors = {}
    for r in pg:
        dors.setdefault(r[1], {}).setdefault(r[2], 0)
        dors[r[1]][r[2]] += 1
    raw = {v: k for k, v in nidx.items()}
    for i, n in enumerate(names):
        team, rawname = raw[i]
        dorsal = max(dors[i].items(), key=lambda x: x[1])[0]
        f = find_ficha(plant, team, rawname, dorsal)
        n += [f[3], f[2]] if f else ["", None]
        if not f and plant:
            sin_ficha.append(f"{SHORT[team]} {dorsal} {n[0]}")
    played = {(TEAMS[g[2]], TEAMS[g[3]]) for g in games}
    fut = [[j, TID[h], TID[a], f] for (h, a), (j, f) in cal.items() if (h, a) not in played]
    hoy = date.today()
    pendientes_pasados = [f"J{j} {SHORT[h]} - {SHORT[a]} ({f})" for (h, a), (j, f) in cal.items()
                          if (h, a) not in played and to_date(f) < (hoy.year, hoy.month, hoy.day)]
    last = max(games, key=lambda g: to_date(g[1]))[1] if games else hoy.strftime("%d/%m/%Y")
    data = dict(updated=last, teams=[[SHORT[t], FULL[t]] for t in TEAMS], me=TID[MI_EQUIPO], games=games,
                tg=tg, players=names, pg=pg, fut=fut, cols=COLS)
    # vídeos: data/videos.csv tiene una fila por partido jugado; se conserva lo escrito y se añaden los partidos nuevos
    vids, extra = {}, []
    if os.path.exists(VIDEOS):
        with open(VIDEOS, encoding="utf-8") as fh:
            for line in list(fh)[1:]:
                c = [x.strip() for x in line.rstrip("\n").split(";")]
                if len(c) >= 5 and c[4]:
                    if (c[2], c[3]) in cal:
                        vids[(c[2], c[3])] = c[4]
                    else:
                        extra.append(line.rstrip("\n"))
    with open(VIDEOS, "w", encoding="utf-8") as fh:
        fh.write("jornada;fecha;local;visitante;video\n")
        jugados = set()
        for g in sorted(games, key=lambda g: (g[0], to_date(g[1]))):
            k = (TEAMS[g[2]], TEAMS[g[3]])
            jugados.add(k)
            fh.write(f"{g[0]};{g[1]};{k[0]};{k[1]};{vids.get(k, '')}\n")
        # vídeos de partidos que aún no están en los datos (se usarán cuando se capturen)
        for k, url in vids.items():
            if k not in jugados:
                j, f = cal[k]
                fh.write(f"{j};{f};{k[0]};{k[1]};{url}\n")
        for line in extra:
            fh.write(line + "\n")
    videos = {str(i): vids[(TEAMS[g[2]], TEAMS[g[3]])] for i, g in enumerate(games) if (TEAMS[g[2]], TEAMS[g[3]]) in vids}
    if videos:
        data["videos"] = videos
    pbp, pbp_ok = jugadas.load_for_web(data)
    if pbp:
        data["pbp"], data["pbp_ok"] = pbp, pbp_ok
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
    print(f"OK: {len(games)} partidos, {len(names)} jugadores, {len(fut)} partidos pendientes. Datos hasta el {last}."
          + (f" Jugada a jugada de {len(pbp)} partidos." if pbp else "") + (f" Vídeo de {len(videos)} partidos." if videos else ""))
    for a in avisos:
        print("AVISO:", a)
    if sin_ficha:
        print(f"{len(sin_ficha)} jugadores sin puesto en data/plantillas.csv (la web lo estima por sus números):")
        print("  " + ", ".join(sin_ficha))
    if sin_excel:
        print(f"{len(sin_excel)} partidos sin Excel, sacados del jugada a jugada: " + ", ".join(sin_excel))
    if malas:
        print("Capturas incompletas que NO se han usado (repite la captura): " + ", ".join(malas))
    if pendientes_pasados:
        print("Partidos con fecha ya pasada sin datos (¿aplazados o sin capturar?):")
        for p in pendientes_pasados:
            print("  -", p)


if __name__ == "__main__":
    main()
