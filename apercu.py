"""Aperçu d'une brute FITS : sous-échantillonnage + étirement automatique (comme l'autostretch de NINA)."""
import numpy as np
from PIL import Image

TYPES = {8: ">u1", 16: ">i2", 32: ">i4", -32: ">f4", -64: ">f8"}


def lire_fits(chemin):
    with open(chemin, "rb") as fh:
        cartes, entete = {}, 0
        while True:
            bloc = fh.read(2880)
            if len(bloc) < 2880:
                return None
            entete += 2880
            fin = False
            for i in range(0, 2880, 80):
                c = bloc[i:i + 80].decode("latin-1")
                if c.startswith("END"):
                    fin = True
                    break
                if c[8:10] == "= ":
                    cartes[c[:8].strip()] = c[10:].split("/")[0].strip().strip("'").strip()
            if fin:
                break
        bitpix, nx, ny = int(cartes["BITPIX"]), int(cartes["NAXIS1"]), int(cartes["NAXIS2"])
        if int(cartes.get("NAXIS", 2)) > 2 and int(cartes.get("NAXIS3", 1)) > 1:
            pass  # image couleur : on ne garde que le premier plan
        data = np.frombuffer(fh.read(nx * ny * abs(bitpix) // 8), dtype=TYPES[bitpix])
    data = data.astype(np.float32).reshape(ny, nx)
    data = data * float(cartes.get("BSCALE", 1)) + float(cartes.get("BZERO", 0))
    return data, cartes


def etirer(img):
    """Étirement par fonction de transfert des tons moyens (MTF), cible fond de ciel à 0,2."""
    lo = np.percentile(img, 0.5)
    hi = np.percentile(img, 99.97)
    x = np.clip((img - lo) / max(hi - lo, 1e-6), 0, 1)
    med = float(np.median(x))
    cible = 0.20
    m = (med * (1 - cible)) / max(med * (1 - 2 * cible) + cible, 1e-6) if med > 0 else 0.5
    m = min(max(m, 1e-4), 0.9999)
    return ((m - 1) * x) / ((2 * m - 1) * x - m)


def apercu(chemin, dest, largeur=900):
    r = lire_fits(chemin)
    if r is None:
        return False
    data, _ = r
    pas = max(1, data.shape[1] // largeur)
    if pas > 1:  # moyenne par blocs : moins de bruit qu'un simple pas
        h, w = (data.shape[0] // pas) * pas, (data.shape[1] // pas) * pas
        data = data[:h, :w].reshape(h // pas, pas, w // pas, pas).mean(axis=(1, 3))
    if not np.isfinite(data).all() or float(np.std(data)) < 1e-3:
        return False
    x = etirer(data)
    noirs, blancs = float((x < 0.02).mean()), float((x > 0.98).mean())
    if noirs > 0.35 or blancs > 0.20:      # image tronquée, saturée ou défectueuse
        return False
    img = (x * 255).astype(np.uint8)
    Image.fromarray(img, "L").save(dest, "JPEG", quality=82, optimize=True, progressive=True)
    return True
