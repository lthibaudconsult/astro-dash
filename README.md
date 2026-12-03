# Observatoire — tableau de bord et galerie astro auto-hébergés

Tableau de bord d'astrophotographie qui tourne sur un NAS, sans service externe ni IA : il suit les cibles en cours d'acquisition, compte l'intégration par filtre et par nuit, repère ce qui attend un traitement et présente les images finales dans une galerie. La page s'intègre aussi dans Home Assistant comme onglet de la barre latérale.

![Projets en cours](docs/projets.png)

## Ce qu'il affiche

- **Résumé** : intégration totale, cibles en acquisition, à traiter, terminées, dernière nuit.
- **Projets** : une carte par cible avec un aperçu de la dernière nuit (une brute étirée automatiquement), les heures par filtre aux couleurs Ha / OIII / SII / LRGB, les instruments utilisés et les nuits des 45 derniers jours.
- **Toutes les cibles** : tableau triable avec recherche et filtres par statut ou instrument.
- **Galerie** : les images finales regroupées par cible, à afficher en grand.
- **Fiche d'une cible** : heures par filtre (acquisition et archive), histogramme des nuits, traitements réalisés, dernière brute, images finales, chemin réseau du dossier à copier.
- **Vision nocturne** : toute la page passe en rouge pour l'utiliser au télescope.

![Galerie](docs/galerie.png)

## Fonctionnement

Deux conteneurs Docker :

| Conteneur | Rôle |
|---|---|
| `astro-dash-indexeur` | Toutes les heures : range les images finales, lit les brutes et les traitements, écrit `www/data.json`, les vignettes et les aperçus |
| `astro-dash-web` | Nginx qui sert la page statique `www/index.html` |

L'indexeur (`astro_dash.py`) :

1. **Copie** les images finales (`.jpg`, `.png`) des dossiers de cibles vers `astrophoto/Photos traitées/<cible>/`. Les originaux ne bougent jamais, chaque copie est notée dans `rangement.log`. Les captures d'écran et les images de timelapse sont écartées.
2. **Lit les brutes** en cours d'acquisition (`robocopy/<tube>/<cible>/`) et archivées (`astrophoto/Cibles/<cible>/Brutes/`). Filtre, temps de pose et nuit sont tirés du nom de fichier quand c'est possible, sinon de l'en-tête FITS. Un cache évite de relire les fichiers déjà connus : après la première analyse, une mise à jour prend une vingtaine de secondes.
3. **Détermine le statut** de chaque cible : « en acquisition » si des brutes sont plus récentes que le dernier traitement, « terminée » s'il existe au moins une image finale.
4. **Génère un aperçu** de la dernière nuit (`apercu.py`) : une brute du milieu de nuit, étirée automatiquement, avec repli si l'image est défectueuse.

La page est un seul fichier HTML sans dépendance, qui recharge ses données toutes les 15 minutes.

## Arborescence attendue

```
<ASTRO_DATA>/
   robocopy/<tube>/<cible>/...          brutes de la nuit, copiées depuis le PC d'acquisition
   astrophoto/
      Cibles/<cible>/Brutes/...         brutes archivées
      Cibles/<cible>/Stacks/...         traitements et images finales
      Divers/<catégorie>/               soleil, comètes, etc.
      Photos traitées/                  rempli par l'indexeur (copies)
```

Les dossiers d'instrument nommés `Tube_Caméra` (par exemple `FSQ85_ATR2600M`) servent à afficher l'instrument utilisé.

## Installation

```bash
git clone https://github.com/lthibaudconsult/astro-dash.git
cd astro-dash
cp .env.example .env        # puis renseigner ASTRO_DATA_HOTE
docker compose up -d
```

La page est ensuite sur `http://<serveur>:8766`.

- Dans `www/index.html`, la constante `PARTAGE` définit le chemin réseau affiché dans les fiches (par exemple `\\NAS\partage\`).
- **Home Assistant** : ajoutez un tableau de bord de type « Page web » pointant vers l'adresse de la page. Si Home Assistant est ouvert en HTTPS, la page doit l'être aussi (via un reverse proxy), sinon le navigateur la bloque.

## Licence

MIT, voir [LICENSE](LICENSE).
