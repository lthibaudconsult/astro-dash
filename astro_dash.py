"""Tableau de bord astro : rangement des images finales + données du site.

Tourne dans le conteneur astro-dash-indexeur (toutes les heures). Il :
  1. copie les images finales (.jpg/.jpeg/.png) trouvées dans astrophoto/Cibles et astrophoto/Divers
     vers astrophoto/Photos traitées/<cible>/ (copie seulement : les originaux restent en place) ;
  2. lit les brutes en cours d'acquisition (robocopy) et archivées (astrophoto/Cibles/*/Brutes),
     et les traitements (Stacks), pour calculer l'intégration par cible, filtre et nuit ;
  3. écrit www/data.json et les vignettes www/thumbs + www/full pour le site.
Rien n'est jamais supprimé ni déplacé hors du dossier du tableau de bord.
"""
import hashlib, json, os, re, shutil, sys, time
from collections import defaultdict

DATA = os.environ.get("ASTRO_DATA", "/data")
ROBO = os.path.join(DATA, "robocopy")
ASTRO = os.path.join(DATA, "astrophoto")
CIB = os.path.join(ASTRO, "Cibles")
DIVERS = os.path.join(ASTRO, "Divers")
PHOTOS = os.path.join(ASTRO, "Photos traitées")
APP = os.path.dirname(os.path.abspath(__file__))
WWW = os.path.join(APP, "www")
CACHE_F = os.path.join(APP, "cache.json")
JOURNAL = os.path.join(APP, "rangement.log")

RAW = (".fits", ".fit", ".fts", ".xisf")
COPIER = (".jpg", ".jpeg", ".png")
RX_TIMELAPSE = re.compile(r"(?i)^(LRT_|DSC|IMG_|_MG_)\d+")
SKIP_DIRS = {"calibrated", "registered", "cosmetized", "debayered", "logs", "fastintegration", "_a_supprimer",
             "rejet", "flat", "flats", "flatwizard", "dark", "darks", "bias", "flat_dark", "darkflat", "@eadir", "#recycle"}
NOT_LIGHT = re.compile(r"(^|[_\-/ ])(flat|flats|dark|darks|bias|darkflat|flatdark|snapshot)([_\-/ .]|$)", re.I)
FILTRES = {"h": "Ha", "ha": "Ha", "halpha": "Ha", "s": "SII", "sii": "SII", "s2": "SII", "o": "OIII", "oiii": "OIII",
           "o3": "OIII", "l": "L", "lum": "L", "luminance": "L", "r": "R", "red": "R", "g": "G", "green": "G", "b": "B",
           "blue": "B", "lpro": "L-Pro", "l-pro": "L-Pro", "uvir": "UV/IR", "duo": "Duo", "lenhance": "L-eNhance",
           "lextreme": "L-eXtreme", "osc": "OSC", "nofilter": "OSC"}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def norm_filtre(f):
    if not f:
        return None
    k = re.sub(r"[^a-z0-9\-]", "", str(f).lower())
    return FILTRES.get(k, str(f).strip()[:10] or None)


def base_cible(nom):
    nom = re.sub(r"(?i)\s*\b(panel|pane|panneau|oane)\s*\d+\b", "", nom).strip()
    return re.sub(r"\s+", " ", nom)


def cle(nom):
    return re.sub(r"[^a-z0-9]", "", base_cible(nom).split(" - ")[0].lower())


RX_LIGHT = re.compile(r"_LIGHT_\d+_-?\d+_(\d+(?:\.\d+)?)_([A-Za-z0-9]+)_", re.I)
RX_EXP = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s?s(?=[_\-.( ]|$)", re.I)
RX_FILT_TS = re.compile(r"-([A-Za-z][A-Za-z0-9]{0,8})-(\d{14})-")
RX_FILT_DIR = re.compile(r"FILTER-([A-Za-z0-9]+)", re.I)
RX_NIGHT = re.compile(r"(20\d\d-\d\d-\d\d)")
RX_TS = re.compile(r"(20\d\d)(\d\d)(\d\d)\d{6}")


def depuis_nom(chemin):
    nom = os.path.basename(chemin)
    filtre = exp = None
    m = RX_LIGHT.search(nom)
    if m:
        exp, filtre = float(m.group(1)), m.group(2)
    else:
        m = RX_EXP.search(nom)
        if m:
            exp = float(m.group(1))
        if "_ROT" in nom:
            filtre = nom.split("_ROT")[0].split("_")[-1]
        else:
            m = RX_FILT_TS.search(nom)
            if m:
                filtre = m.group(1)
    if not filtre:
        m = RX_FILT_DIR.search(chemin)
        if m:
            filtre = m.group(1)
    m = RX_NIGHT.search(chemin)
    nuit = m.group(1) if m else None
    if not nuit:
        m = RX_TS.search(nom)
        nuit = f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None
    return filtre, exp, nuit


def depuis_entete(chemin):
    try:
        with open(chemin, "rb") as fh:
            tete = fh.read(65536 if chemin.lower().endswith(".xisf") else 23040)
    except OSError:
        return None, None, None
    txt = tete.decode("latin-1", "replace")
    if chemin.lower().endswith(".xisf"):
        f = re.search(r'name="FILTER"[^>]*value="([^"]*)"', txt)
        e = re.search(r'name="(?:EXPTIME|EXPOSURE)"[^>]*value="([^"]*)"', txt)
        d = re.search(r'name="DATE-OBS"[^>]*value="([^"]*)"', txt)
        try:
            ev = float(e.group(1)) if e else None
        except ValueError:
            ev = None
        return (f.group(1) if f else None, ev, d.group(1)[:10] if d else None)
    cartes = {}
    for i in range(0, len(txt), 80):
        c = txt[i:i + 80]
        if c.startswith("END "):
            break
        if c[8:10] == "= ":
            cartes[c[:8].strip()] = c[10:].split("/")[0].strip().strip("'").strip()
    try:
        exp = float(cartes.get("EXPTIME") or cartes.get("EXPOSURE") or "")
    except ValueError:
        exp = None
    d = cartes.get("DATE-LOC") or cartes.get("DATE-OBS")
    return cartes.get("FILTER"), exp, d[:10] if d else None


cache = {}
try:
    cache = json.load(open(CACHE_F, encoding="utf-8"))
except Exception:
    cache = {}
lectures = {"cache": 0, "nom": 0, "entete": 0}


def info_brute(chemin, st):
    c = cache.get(chemin)
    if c and c["m"] == int(st.st_mtime) and c["s"] == st.st_size:
        lectures["cache"] += 1
        return c["f"], c["e"], c["n"]
    f, e, n = depuis_nom(chemin)
    if f and e:
        lectures["nom"] += 1
    else:
        hf, he, hn = depuis_entete(chemin)
        f, e, n = f or hf, e or he, n or hn
        lectures["entete"] += 1
    if not n:
        n = time.strftime("%Y-%m-%d", time.localtime(st.st_mtime - 12 * 3600))
    cache[chemin] = {"m": int(st.st_mtime), "s": st.st_size, "f": f, "e": e, "n": n}
    return f, e, n


def nouvelle():
    return {"arch": defaultdict(lambda: [0, 0.0]), "acq": defaultdict(lambda: [0, 0.0]),
            "nuits_arch": defaultdict(float), "nuits_acq": defaultdict(float), "tubes": set(), "tubes_acq": set(),
            "octets": 0, "stacks": [], "rendus": [], "dossier": None, "derniere": (0, None), "nuit_max": "", "poses_nuit": []}


cibles = defaultdict(nouvelle)
noms = {}


RX_PAS_TUBE = re.compile(r"(?i)^(\.|panneau\s*\d+|panel\s*\d+|_autres|autres|inconnu|nouveau dossier|light|lights|20\d\d-\d\d-\d\d.*)$")


def nom_tube(x):
    """'FSQ85_ATR2600M' -> 'FSQ85', 'C8 Edge_ASI533MM' -> 'C8 Edge' : le tube sans la caméra."""
    return x.split("_")[0].strip() or x


def parcourir(racine, k, tube_fixe, acquisition):
    t = cibles[k]
    for root, ds, fs in os.walk(racine, onerror=lambda e: None):
        ds[:] = [d for d in ds if d.lower() not in SKIP_DIRS]
        rel = os.path.relpath(root, racine)
        if NOT_LIGHT.search(rel.replace(os.sep, "/")):
            continue
        # dossiers d'instrument nommés « Tube_Caméra » (FSQ85_ATR2600M, C8 Edge_ASI533MM...)
        tube = tube_fixe or next((nom_tube(x) for x in rel.split(os.sep) if "_" in x[1:] and not RX_PAS_TUBE.match(x)), None)
        for f in fs:
            if not f.lower().endswith(RAW) or NOT_LIGHT.search(f):
                continue
            p = os.path.join(root, f)
            try:
                st = os.stat(p)
            except OSError:
                continue
            filtre, exp, nuit = info_brute(p, st)
            if p.lower().endswith((".fits", ".fit", ".fts")) and nuit:
                if st.st_mtime > t["derniere"][0]:
                    t["derniere"] = (st.st_mtime, p)
                if nuit > t["nuit_max"]:
                    t["nuit_max"], t["poses_nuit"] = nuit, []
                if nuit == t["nuit_max"]:
                    t["poses_nuit"].append((st.st_mtime, p))
            if not exp or exp <= 0:
                continue
            filtre = norm_filtre(filtre) or "?"
            src = t["acq"] if acquisition else t["arch"]
            src[filtre][0] += 1
            src[filtre][1] += exp
            (t["nuits_acq"] if acquisition else t["nuits_arch"])[nuit] += exp
            if tube:
                (t["tubes_acq"] if acquisition else t["tubes"]).add(tube)
            t["octets"] += st.st_size


debut = time.time()

# 1) Archive : astrophoto/Cibles/<cible>/{Brutes, Stacks, rendus}
for nom in sorted(os.listdir(CIB)) if os.path.isdir(CIB) else []:
    dossier = os.path.join(CIB, nom)
    if not os.path.isdir(dossier) or nom.startswith((".", "@", "_")):
        continue
    k = cle(nom)
    noms[k] = base_cible(nom)
    cibles[k]["dossier"] = os.path.relpath(dossier, DATA)
    if os.path.isdir(os.path.join(dossier, "Brutes")):
        parcourir(os.path.join(dossier, "Brutes"), k, None, False)
    for f in os.listdir(dossier):
        if f.lower().endswith(COPIER) and os.path.isfile(os.path.join(dossier, f)):
            cibles[k]["rendus"].append((os.path.join(dossier, f), None))
    stk = os.path.join(dossier, "Stacks")
    if os.path.isdir(stk):
        for s in sorted(os.listdir(stk)):
            sp = os.path.join(stk, s)
            if not os.path.isdir(sp) or s.lower() in SKIP_DIRS:
                continue
            masters, dates = [], []
            for sous in (sp, os.path.join(sp, "master")):
                if not os.path.isdir(sous):
                    continue
                for f in os.listdir(sous):
                    fp = os.path.join(sous, f)
                    if not os.path.isfile(fp):
                        continue
                    dates.append(os.path.getmtime(fp))
                    if sous.endswith("master") and f.lower().endswith((".xisf", ".fits", ".fit")):
                        masters.append(f)
                    if f.lower().endswith(COPIER):
                        cibles[k]["rendus"].append((fp, s))
            cibles[k]["stacks"].append({"nom": s, "masters": len(masters),
                                        "date": time.strftime("%Y-%m-%d", time.localtime(max(dates))) if dates else None})
log("archive lue", round(time.time() - debut), "s")

# 2) Acquisition en cours : robocopy/<tube>/<cible>/
for tube in sorted(os.listdir(ROBO)) if os.path.isdir(ROBO) else []:
    tp = os.path.join(ROBO, tube)
    if not os.path.isdir(tp):
        continue
    for nom in sorted(os.listdir(tp)):
        cp = os.path.join(tp, nom)
        if not os.path.isdir(cp) or nom.lower() in SKIP_DIRS or NOT_LIGHT.search(nom):
            continue
        k = cle(nom)
        noms.setdefault(k, base_cible(nom))
        parcourir(cp, k, tube, True)
log("robocopy lu", round(time.time() - debut), "s")
json.dump(cache, open(CACHE_F + ".tmp", "w", encoding="utf-8"))
os.replace(CACHE_F + ".tmp", CACHE_F)

# 3) Rangement : copie des images finales vers « Photos traitées »
copies = []
os.makedirs(PHOTOS, exist_ok=True)


def copier(src, dossier_dest, nom_dest):
    try:
        st = os.stat(src)
    except OSError:
        return
    if st.st_size < 30_000:
        return
    os.makedirs(dossier_dest, exist_ok=True)
    dest = os.path.join(dossier_dest, nom_dest)
    if os.path.exists(dest):
        if os.path.getsize(dest) == st.st_size:
            return
        racine, ext = os.path.splitext(nom_dest)
        dest = os.path.join(dossier_dest, f"{racine} ({time.strftime('%Y-%m-%d', time.localtime(st.st_mtime))}){ext}")
        if os.path.exists(dest):
            return
    shutil.copy2(src, dest)
    copies.append((os.path.relpath(src, DATA), os.path.relpath(dest, DATA)))


for k, t in cibles.items():
    for src, stack in t["rendus"]:
        nom = os.path.basename(src)
        copier(src, os.path.join(PHOTOS, noms.get(k, k)), f"{stack} - {nom}" if stack else nom)
if os.path.isdir(DIVERS):
    for cat in sorted(os.listdir(DIVERS)):
        cp = os.path.join(DIVERS, cat)
        if not os.path.isdir(cp) or cat.lower() == "documents":
            continue
        # Seulement les images posées directement dans Divers/<catégorie> : les sous-dossiers contiennent
        # les sorties automatiques (JSol'Ex, AutoStakkert) et les images de timelapse.
        for f in sorted(os.listdir(cp)):
            if f.lower().endswith(COPIER) and not RX_TIMELAPSE.match(f) and os.path.isfile(os.path.join(cp, f)):
                copier(os.path.join(cp, f), os.path.join(PHOTOS, "Divers", cat), f)
if copies:
    with open(JOURNAL, "a", encoding="utf-8") as j:
        for s, d in copies:
            j.write(f"{time.strftime('%Y-%m-%d %H:%M')}\tCOPIE\t{s}\t->\t{d}\n")
log("rangement :", len(copies), "image(s) copiee(s)")

# 4) Galerie : tout ce qui est dans « Photos traitées » (y compris ce que tu y déposes toi-même)
try:
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = None
except ImportError:
    Image = None
os.makedirs(os.path.join(WWW, "thumbs"), exist_ok=True)
os.makedirs(os.path.join(WWW, "full"), exist_ok=True)
galerie, gardees = [], set()
VUES = (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff")


def miniature(src, dest, cote):
    if os.path.exists(dest + ".ecartee"):
        return False
    if os.path.exists(dest) or not Image:
        return os.path.exists(dest)
    try:
        im = Image.open(src)
        im.seek(0)
        im = ImageOps.exif_transpose(im)
        if im.mode in ("I;16", "I;16B", "I;16L", "I"):
            im = im.point(lambda v: v / 256).convert("L")
        im = im.convert("RGB")
        im.thumbnail((cote, cote))
        if cote <= 720:
            from PIL import ImageStat
            if sum(ImageStat.Stat(im).mean) / 3 > 175:   # capture d'écran, tableau : pas une photo du ciel
                open(dest + ".ecartee", "w").close()
                return False
        im.save(dest + ".tmp.jpg", "JPEG", quality=84, optimize=True, progressive=True)
        os.replace(dest + ".tmp.jpg", dest)
        return True
    except Exception as e:
        log("   image illisible", os.path.basename(src), e)
        return False


for root, ds, fs in os.walk(PHOTOS):
    ds[:] = [d for d in ds if not d.startswith((".", "@", "#"))]
    rel = os.path.relpath(root, PHOTOS)
    parts = [] if rel == "." else rel.split(os.sep)
    vus = {}
    for f in fs:
        st, ext = os.path.splitext(f)
        if ext.lower() not in VUES:
            continue
        rang = {".jpg": 0, ".jpeg": 0, ".png": 1, ".webp": 1, ".tif": 2, ".tiff": 2}[ext.lower()]
        if st.lower() not in vus or rang < vus[st.lower()][0]:
            vus[st.lower()] = (rang, f)
    for _, f in vus.values():
        p = os.path.join(root, f)
        s = os.stat(p)
        h = hashlib.sha1(f"{p}|{s.st_size}|{int(s.st_mtime)}".encode()).hexdigest()[:16]
        if not miniature(p, os.path.join(WWW, "thumbs", h + ".jpg"), 720):
            continue
        miniature(p, os.path.join(WWW, "full", h + ".jpg"), 2400)
        gardees.add(h)
        cat = parts[0] if parts else "Autres"
        galerie.append({"id": h, "titre": os.path.splitext(f)[0], "cible": cle(cat) if cat != "Divers" else None,
                        "groupe": (" / ".join(parts[:2]) if parts else "Autres"), "fichier": os.path.relpath(p, DATA),
                        "date": time.strftime("%Y-%m-%d", time.localtime(s.st_mtime)), "mt": int(s.st_mtime)})
for sous in ("thumbs", "full"):
    for f in os.listdir(os.path.join(WWW, sous)):
        if f.endswith(".jpg") and f[:-4] not in gardees and not os.path.exists(os.path.join(WWW, sous, f + ".ecartee")):
            os.remove(os.path.join(WWW, sous, f))
galerie.sort(key=lambda g: -g["mt"])
log("galerie :", len(galerie), "image(s)")

# 4b) Aperçu de la dernière brute pour les cibles sans image finale
APERCUS = os.path.join(WWW, "apercus")
os.makedirs(APERCUS, exist_ok=True)
apercus = {}
try:
    from apercu import apercu as faire_apercu
except Exception as e:
    faire_apercu = None
    log("apercus indisponibles :", e)
for k, t in cibles.items():
    poses = sorted(t["poses_nuit"])
    if not poses or faire_apercu is None:
        continue
    milieu = len(poses) // 2
    ordre = sorted(range(len(poses)), key=lambda i: abs(i - milieu))[:6]   # le milieu de la nuit, puis ses voisines
    mt = poses[ordre[0]][0]
    dest = os.path.join(APERCUS, k + ".jpg")
    if os.path.exists(dest) and os.path.getmtime(dest) >= max(p[0] for p in poses):
        apercus[k] = f"apercus/{k}.jpg?v={int(os.path.getmtime(dest))}"
        t["derniere"] = (mt, poses[ordre[0]][1])
        continue
    for i in ordre:
        try:
            if faire_apercu(poses[i][1], dest):
                apercus[k] = f"apercus/{k}.jpg?v={int(poses[i][0])}"
                t["derniere"] = poses[i]
                break
        except Exception as e:
            log("   apercu impossible", k, os.path.basename(poses[i][1]), e)
for f in os.listdir(APERCUS):
    if f[:-4] not in apercus:
        os.remove(os.path.join(APERCUS, f))
log("apercus :", len(apercus))

# 5) Synthèse par cible
res = []
images_par_cible = defaultdict(list)
for g in galerie:
    if g["cible"]:
        images_par_cible[g["cible"]].append(g["id"])
for k, t in cibles.items():
    h_arch = sum(v[1] for v in t["arch"].values()) / 3600
    h_acq = sum(v[1] for v in t["acq"].values()) / 3600
    if not (h_arch or h_acq or t["stacks"] or images_par_cible.get(k)):
        continue
    nuits = defaultdict(float)
    for n, s in list(t["nuits_arch"].items()) + list(t["nuits_acq"].items()):
        if n:
            nuits[n] += s
    acq_n = sorted(n for n in t["nuits_acq"] if n)
    der_stack = max((s["date"] or "" for s in t["stacks"]), default="")
    if acq_n and acq_n[-1] > der_stack:
        statut = "acquisition"
    elif images_par_cible.get(k):
        statut = "termine"
    elif t["stacks"]:
        statut = "traitement"
    else:
        statut = "a_traiter"
    filtres = {}
    for src, nom_src in ((t["arch"], "archive"), (t["acq"], "acquisition")):
        for f, (n, s) in src.items():
            d = filtres.setdefault(f, {"archive": 0.0, "acquisition": 0.0, "poses": 0})
            d[nom_src] = round(d[nom_src] + s / 3600, 2)
            d["poses"] += n
    ns = sorted(nuits)
    res.append({"id": k, "nom": noms.get(k, k), "statut": statut, "dossier": t["dossier"],
                "heures": round(h_arch + h_acq, 2), "heures_archive": round(h_arch, 2), "heures_acquisition": round(h_acq, 2),
                "poses": sum(v[0] for v in t["arch"].values()) + sum(v[0] for v in t["acq"].values()),
                "go": round(t["octets"] / 1e9, 1), "filtres": filtres,
                "tubes": sorted(t["tubes"] | t["tubes_acq"]), "tubes_acquisition": sorted(t["tubes_acq"]),
                "nuits": {n: round(nuits[n] / 3600, 2) for n in ns}, "premiere_nuit": ns[0] if ns else None,
                "derniere_nuit": ns[-1] if ns else None, "stacks": t["stacks"], "images": images_par_cible.get(k, []),
                "apercu": apercus.get(k), "derniere_brute": os.path.basename(t["derniere"][1]) if t["derniere"][1] else None})
res.sort(key=lambda r: r["derniere_nuit"] or "", reverse=True)
sortie = {"genere": time.strftime("%Y-%m-%dT%H:%M:%S"), "duree_s": round(time.time() - debut),
          "lectures": lectures, "copies": len(copies), "cibles": res, "galerie": galerie}
json.dump(sortie, open(os.path.join(WWW, "data.json.tmp"), "w", encoding="utf-8"), ensure_ascii=False)
os.replace(os.path.join(WWW, "data.json.tmp"), os.path.join(WWW, "data.json"))
log("termine :", len(res), "cibles,", len(galerie), "images,", lectures, "en", sortie["duree_s"], "s")
