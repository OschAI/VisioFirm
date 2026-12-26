<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/brand/lexend-landing-dark.webp">
  <img src="docs/media/brand/lexend-landing.webp" alt="VisioFirm" width="420">
</picture>

# VisioFirm : l'annotation rapide et largement automatisée pour la vision par ordinateur

[English](README.md) · **Français**

[![CI](https://github.com/OschAI/VisioFirm/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/OschAI/VisioFirm/actions/workflows/ci.yml)
[![CodeQL](https://github.com/OschAI/VisioFirm/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/OschAI/VisioFirm/actions/workflows/codeql.yml)
[![GitHub Stars](https://img.shields.io/github/stars/OschAI/VisioFirm?style=social)](https://github.com/OschAI/VisioFirm/stargazers)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://github.com/OschAI/VisioFirm/blob/main/LICENSE)
[![PyPI](https://img.shields.io/pypi/v/visiofirm.svg)](https://pypi.org/project/visiofirm/)
[![Python Version](https://img.shields.io/badge/python-3.11%2B-blue)](https://www.python.org/)
[![arXiv](https://img.shields.io/badge/arXiv-2509.04180-b31b1b.svg)](https://arxiv.org/abs/2509.04180)

**VisioFirm** est un outil open source d'annotation de jeux de données pour la
vision par ordinateur. Un modèle fait le premier passage ; vous vérifiez et
corrigez au lieu de tout dessiner. Il tourne sur un ordinateur portable avec
une seule commande, ou en serveur multi-utilisateur derrière nginx et
PostgreSQL, à partir du même code.

![VisioFirm en 25 secondes : tracer une boîte, les propositions de l'IA, la segmentation en un clic et une boîte 3D à partir d'une seule photo](https://raw.githubusercontent.com/OschAI/VisioFirm/v2.0.0b1/docs/media/overview.webp)

> [!NOTE]
> **Nouveautés de la 2.0 bêta**
> * **OCR sur images :** un préréglage *Text recognition (OCR)* et un type
>   `text_region` : boîtes, boîtes orientées ou polygones portant une
>   transcription, une langue, une lisibilité, une granularité et un ordre de
>   lecture. Moteurs locaux (RapidOCR avec PP-OCRv5 ONNX par défaut, docTR,
>   Tesseract), relecture en ligne avec filtres de confiance, recherche plein
>   texte, exports et imports COCO-Text, ICDAR, PAGE-XML et PaddleOCR.
> * **Projets multi-tâches et registre des types d'annotation**, équipes,
>   relecture, plusieurs annotateurs par image, incidents, kit de composants et
>   SDK Python v2 typé.
> * **Interopérabilité et webhooks :** imports et exports CVAT XML 1.1 (images
>   et pistes vidéo avec attributs et squelettes), Label Studio JSON (les
>   prédictions restent des prédictions), LabelMe JSON et DOTA ; webhooks
>   signés HMAC-SHA256 par projet ou organisation, avec tentatives, journal des
>   livraisons et envoi de test.
> * **Champs, métadonnées, événements de timeline et colonnes personnalisées**
>   sur tous les projets : champs typés par élément, métadonnées en lecture
>   seule depuis des fichiers CSV/JSON, événements et segments vidéo avec
>   compteurs dérivés, jusqu'à 10 colonnes de grille triables et filtrables,
>   schéma `project.json` versionné avec aperçu d'impact, et cinq modèles de
>   projet dont l'exemple vidéo pack-picks.
> * **Gestionnaire de données et analyses :** constructeur de filtres structuré
>   avec groupes ET/OU enregistré dans l'URL et la vue, tris par date de mise à
>   jour, confiance, accord, incertitude, objets et commentaires, actions en
>   masse sur toutes les images correspondantes en tâches de fond, suivi du
>   temps actif dans l'éditeur, et une page Analytique par projet (par personne
>   et par jour, export CSV) avec temps et précision dans la console
>   d'administration.
> * **L'éditeur au clavier :** une touche pour n'importe quelle classe, des
>   raccourcis modifiables, une palette de commandes
>   (<kbd>Ctrl</kbd>+<kbd>K</kbd>), un mode attributs qui passe d'objet en
>   objet, le guide d'annotation dans l'éditeur, et l'historique des
>   modifications et des enregistrements de l'image.
>
> Tout le détail est dans le [journal des modifications](CHANGELOG.md) (en anglais).

## Installation

VisioFirm demande Python 3.11 ou plus récent, ou seulement Docker.

### Avec un gestionnaire de paquets Python

**pip**

```bash
pip install -U visiofirm
```

**uv**

```bash
uv tool install visiofirm        # la commande visiofirm, dans son propre environnement
uvx visiofirm                    # ou la lancer une fois sans l'installer
uv pip install -U visiofirm      # ou dans l'environnement actif
```

**conda** (VisioFirm s'installe depuis PyPI dans un environnement conda)

```bash
conda create -n visiofirm python=3.12
conda activate visiofirm
pip install -U visiofirm
```

Choisissez les extras dont vous avez besoin, avec n'importe lequel d'entre eux,
par exemple `pip install -U 'visiofirm[all]'` ou `uv tool install 'visiofirm[all]'` :

| Extra | Ajoute | Pour |
|---|---|---|
| *(aucun)* | l'application seule : API, interface et stockage | un serveur qui ne sert que l'annotation (environ 300 Mo, 500 Mo sous Linux) |
| `inference` | torch, transformers | la pré-annotation (Grounding DINO, RT-DETRv2), la segmentation et le suivi SAM 2.1, la profondeur (environ 1,6 Go en tout, plus avec CUDA) |
| `ultralytics` | `inference`, plus ultralytics | YOLO26, YOLOE, YOLO-World, vos propres poids YOLO, les têtes de profondeur YOLO (AGPL-3.0, pas dans `all`) |
| `postgres` | psycopg | PostgreSQL au lieu du fichier SQLite par défaut |
| `queue` | redis | répartir les tâches entre des processus `visiofirm worker` |
| `plots` | matplotlib | les fonctions de tracé du SDK Python |
| `parquet` | pyarrow | l'export VisioFirm Parquet, toutes les tâches dans une table |
| `ocr` | rapidocr, onnxruntime | lire le texte des images (RapidOCR) |
| `doctr` | `inference`, plus docTR | un second moteur de lecture de texte, pour les documents (pas dans `all`) |
| `all` | tout sauf `doctr` et `ultralytics` | un poste de travail |

Après `ocr`, `doctr`, `ultralytics` ou `all`, lancez
`pip install --force-reinstall --no-deps opencv-contrib-python-headless` : ces extras peuvent écraser l'OpenCV de VisioFirm
par un autre, auquel manquent la plupart des algorithmes de suivi vidéo. `visiofirm doctor` vous le dit, avec la
commande pour uv aussi.

Depuis un clone, pour le développement :

```bash
git clone https://github.com/OschAI/VisioFirm.git
cd VisioFirm
pip install -e '.[all,dev]'
```

### Avec Docker

Rien d'autre à installer que Docker :

```bash
docker pull ghcr.io/oschai/visiofirm:latest
docker run -d -p 8000:8000 -v visiofirm-data:/data ghcr.io/oschai/visiofirm:latest
```

Ouvrez ensuite http://localhost:8000. Les projets, les comptes et les poids
sont dans le volume `visiofirm-data`.

| Image | Contenu |
|---|---|
| `ghcr.io/oschai/visiofirm:latest` | l'application : API, interface et stockage (amd64, arm64) |
| `ghcr.io/oschai/visiofirm:latest-inference` | l'application et les modèles sur CPU (amd64) |

Pour figer une version, utilisez `1.6.0` (ou `1.6.0-inference`). Voir
[Docker](docs/deployment/docker.md) pour garder les données dans un dossier à
vous, ou pour utiliser PostgreSQL.

## Ce qu'il fait

- **Tous les types d'annotation courants** : boîtes englobantes, boîtes
  orientées, polygones, cartes de segmentation sémantique et classification,
  sur des images et des vidéos, plus points clés avec squelettes sur images et
  vidéo, et polylignes et points sur images, dans un seul éditeur.
- **Attributs sur les objets** : champs typés sur toute classe (liste, choix
  multiple, case à cocher, nombre, texte libre) avec valeurs par défaut,
  champs obligatoires et raccourcis Alt+1–9 ; sur vidéo, valeurs par piste et
  par image avec voies sur la timeline.
- **Plusieurs tâches sur les mêmes images** : un projet multi-tâches demande
  à la fois des boîtes, des boîtes orientées, des polygones et la classe de
  l'image, chacune avec ses propres classes ; un sélecteur au-dessus de
  l'image passe de l'une à l'autre. De nouveaux types d'annotation se
  branchent par un registre.
- **Pré-annotation par IA** : lancez un détecteur sur tout le projet et
  obtenez des propositions, pas un travail fini. Filtrez-les par confiance, par
  classe, par source (modèle ou assistant) et par passage de prédiction,
  révélez-les au premier tracé si besoin, et *Accept predictions* valide d'un
  coup tout ce qui dépasse un seuil. Chaque écriture d'un modèle, d'un agent ou
  d'un import est un **passage de prédiction** ; évaluez-le face à l'ensemble
  Final (précision, rappel, F1 par classe, mAP@0,5 et @0,5:0,95, matrice de
  confusion, FP/FN par image, OKS pour les points clés, CER/WER OCR, deux
  passages côte à côte) et étiquetez les images suivantes par incertitude.
- **Grands projets** : les imports se font par lots, avec progression, reprise
  et annulation ; l'explorateur d'images charge le projet à la demande, si bien
  qu'un million d'images s'ouvre et défile comme dix.
- **Segmentation en un clic** : cliquez sur un objet et SAM 2.1 renvoie son
  contour sous forme de polygone modifiable.
- **Boîtes 3D à partir d'une seule photo** : une profondeur en mètres pour
  chaque pixel, une boîte ajustée en un clic, un nuage de points pour la vérifier.
- **Nuages de points et maillages 3D** : PLY, PCD, LAS/LAZ, OBJ, glTF ou STL
  tels quels, avec des boîtes posées sur la surface et ajustées dans les vues
  de dessus, de côté et de face.
- **Vidéo** : pistes d'objets persistantes d'une image à l'autre ; annotez une
  image et laissez un traqueur suivre les boîtes ou polygones (traqueurs
  OpenCV, interpolation ou propagation SAM 2) ; points clés de squelette suivis
  point par point (interpolation, flux optique de Lucas-Kanade ou modèle de
  pose optionnel) ; attributs par piste et par image avec des voies
  déplaçables sur la timeline.
- **Exports** COCO, YOLO, Pascal VOC, CSV, masques, MOT, KITTI et nuScenes,
  avec répartition entraînement / validation / test, ou toutes les tâches dans
  un seul fichier VisioFirm JSONL ou Parquet.
- **Pensé aussi pour les équipes** : espaces de travail avec les rôles
  propriétaire, éditeur et lecteur, SQLite ou PostgreSQL, et une file d'attente
  pour des processus de modèles séparés.
- **Des erreurs qu'on retrouve** : chaque requête a un identifiant, les
  journaux sont en lignes JSON, et les erreurs inattendues du serveur, des
  tâches, des agents et des navigateurs sont regroupées en incidents expurgés
  dans la console d'administration, avec `visiofirm support-bundle` pour les
  rapports de bogue. Sentry et OpenTelemetry sont optionnels.
- **Plusieurs annotateurs par image** : dans un projet partagé, chaque membre
  peut annoter une image de son côté (à l'aveugle par défaut), puis un onglet
  Comparer apparie leurs passes objet par objet, mesure leur accord avec et
  sans les prédictions de l'IA, et fusionne le résultat dans l'annotation
  finale. Les commentaires, avec @mentions, se trouvent dans un panneau
  repliable à côté de l'image.
- **Files d'attente et relecture en équipe** : attribuez des images ou
  répartissez-les, avancez dans votre file avec « Soumettre et suivante »,
  voyez qui d'autre a une image ouverte (une réservation souple qui ne bloque
  jamais un enregistrement), passez une image en disant pourquoi, et laissez un
  relecteur accepter ou renvoyer les images avec un problème signalé.
  L'échantillonnage, le renvoi des images rejetées et une limite de tâches par
  personne se règlent par projet.
- **Un navigateur d'images à votre mesure** : choisissez, ordonnez et
  enregistrez les colonnes de la liste -- statut, annotateurs, pré-annotateur,
  accord, classes, commentaires et plus -- et les cartes montrent les mêmes
  champs.
- **Rien de perdu, rien de caché** : une pastille à côté d'*Approuver* indique
  si l'image affichée est enregistrée, en cours d'enregistrement, en attente du
  réseau ou refusée, et les enregistrements échoués sont gardés et relancés. La
  pré-annotation, le suivi, les exports et les imports se déroulent dans un
  panneau d'activité, avec progression, compteurs et temps restant, pendant que
  vous continuez à travailler ; un échec dit pourquoi, avec *Réessayer*,
  l'identifiant d'incident à transmettre et, quand la mémoire du GPU est
  épuisée, *Reprendre sur CPU*.
- **Rapide au clavier** : chaque action a un raccourci modifiable, ou se trouve
  en quelques lettres dans la palette de commandes ; les classes ont leurs
  propres touches ; le mode attributs remplit toute une image avec
  <kbd>Tab</kbd> et les chiffres. Le guide d'annotation s'ouvre dans l'éditeur
  à chaque changement, et l'historique revient à n'importe quelle étape.
- **Des réglages qui ne gênent pas** : les classes, couleurs, épaisseurs de
  trait et le guide d'annotation d'un projet au même endroit, visibilité privée
  ou partagée, transfert, archivage (lecture seule) et suppression ; et des
  préférences d'affichage personnelles (opacité, épaisseur des traits,
  étiquettes, réticule, sauvegarde automatique…) appliquées en direct dans
  l'éditeur. Tout cela est aussi dans l'API, le SDK et les outils des agents.
- **Connexion sécurisée** : clés d'accès (passkeys), connexion en deux étapes
  avec une application d'authentification et des codes de secours, une liste
  des sessions ouvertes que vous pouvez fermer, et des jetons d'accès limités à
  certains projets, en lecture seule ou en lecture-écriture, avec une date
  d'expiration.
- **Un assistant et vos propres agents** : branchez n'importe quel modèle
  compatible OpenAI (Ollama, LM Studio, vLLM, une API hébergée) et demandez-lui
  d'annoter en langage courant, ou laissez Claude Code, Codex et d'autres
  clients MCP travailler sur un projet avec leurs propres jetons révocables.
  Leurs boîtes arrivent comme des prédictions, et toute action destructive
  attend votre accord.
- **Versions de jeux de données** : commit, tag, diff et export depuis un tag,
  depuis le navigateur, l'API ou une ligne de commande à la git.
- **Formats ouverts et webhooks** : imports et exports CVAT XML 1.1 (images
  et pistes vidéo avec attributs et squelettes), Label Studio JSON (les
  prédictions restent des prédictions), LabelMe JSON et DOTA ; abonnements
  webhooks par projet ou par organisation sur le catalogue d'événements, avec
  signature HMAC-SHA256, tentatives, journal des livraisons et envoi de test.

## Le voir en action

**Pré-annotation par IA** : des modèles à vocabulaire ouvert ou pré-entraînés
proposent, vous décidez.

![Pré-annotation par IA : lancer un modèle sur le projet, filtrer par confiance et accepter les prédictions](https://raw.githubusercontent.com/OschAI/VisioFirm/v2.0.0b1/docs/media/pre-annotation.webp)

**Segmentation en un clic** : un clic, un polygone modifiable.

![Segmentation en un clic : cliquer sur un objet renvoie son contour sous forme de polygone](https://raw.githubusercontent.com/OschAI/VisioFirm/v2.0.0b1/docs/media/one-click.webp)

**Boîtes 3D** : la profondeur à partir d'une seule photo, une boîte métrique
en un clic, et un nuage de points à faire tourner.

![Annotation 3D : estimation de la profondeur, une boîte 3D en un clic, le nuage de points et ses dimensions en mètres](https://raw.githubusercontent.com/OschAI/VisioFirm/v2.0.0b1/docs/media/three-d.webp)

**Nuages de points et maillages 3D** : PLY, PCD, LAS, OBJ, glTF ou STL tels
quels, avec des boîtes posées sur la surface et ajustées dans les vues de
dessus, de côté et de face.

![Scènes 3D : un clic sur un objet d'un nuage de points donne une boîte, avec ses vues de dessus, de côté et de face, puis la scène tourne](https://raw.githubusercontent.com/OschAI/VisioFirm/v2.0.0b1/docs/media/three-d-scenes.webp)

**Segmentation sémantique** : une classe pour chaque pixel, peinte au pinceau,
au remplissage ou d'un clic SAM, ou proposée par un modèle de scène.

![Segmentation sémantique : la carte d'un modèle de scène approuvée, puis corrigée par des remplissages en un clic, au remplissage et au pinceau](https://raw.githubusercontent.com/OschAI/VisioFirm/v2.0.0b1/docs/media/semantic-segmentation.webp)

**Suivi vidéo** : annotez une image ou deux, suivez le reste.

![Annotation vidéo : dessiner sur deux images et laisser un traqueur suivre la voiture entre les deux](https://raw.githubusercontent.com/OschAI/VisioFirm/v2.0.0b1/docs/media/tracking.webp)

[Vingt-quatre courts films](https://oshai.dev/docs/getting-started/video-tutorials/)
(en anglais), avec des sous-titres que vous pouvez masquer, montrent le reste : de
la visite guidée à la relecture, à l'évaluation, à la sécurité de la connexion, à
l'assistant et à Codex. Les photographies sont d'autres personnes :
[crédits](docs/media/CREDITS.md).

## Démarrage rapide

```bash
visiofirm
```

Au premier lancement, il demande sur quelle adresse écouter, où garder les
données et sur quel matériel faire tourner les modèles, et propose de créer
votre premier compte. Puis il ouvre `http://localhost:8000`.

1. **Créez un projet** : choisissez son type (boîte, boîte orientée, polygone,
   segmentation sémantique, classification, vidéo, boîtes 3D à partir de photos
   ou scènes 3D) et ses classes.
2. **Importez** des images, un dossier, une vidéo ou une archive. Les
   annotations COCO ou YOLO d'une archive sont importées avec les images ; les
   fichiers d'annotations non pris en charge ou mal formés (comme les légendes
   COCO ou une config YOLO sans noms) sont ignorés avec leur raison au lieu de
   faire échouer l'import.
3. **Pré-annotez** : choisissez un modèle à vocabulaire ouvert, pré-entraîné ou
   le vôtre, et lancez-le sur le projet.
4. **Corrigez** dans l'éditeur. Appuyez sur <kbd>?</kbd> pour voir les raccourcis clavier.
5. **Exportez** le jeu de données dans le format qu'attend votre code d'entraînement.

## Ligne de commande

```bash
visiofirm                         # démarrer le serveur (comme `visiofirm serve`)
visiofirm doctor                  # ce qui est installé, quel matériel, ce qui est joignable
visiofirm users list|add|passwd|sign-out|reset-2fa|api-key
visiofirm workspaces ...          # les espaces de travail partagés et leurs membres
visiofirm worker                  # exécuter les tâches de modèles dans un processus séparé
visiofirm login <serveur>         # puis clone, push, commit, tag, diff, pull : les jeux de données comme git
visiofirm create|preannotate|accept|evaluate|compare|bulk ...   # et le travail lui-même
```

Les mots de passe sont stockés sous forme de hachages argon2id et ne peuvent
pas être récupérés ; `visiofirm users passwd <utilisateur>` en définit un
nouveau. Voir [docs/cli.md](docs/cli.md).

## SDK Python et API REST

```python
from visiofirm import Box, Client

vf = Client.from_env()  # VISIOFIRM_URL et VISIOFIRM_API_KEY (un jeton depuis Settings > Security)
cars = vf.project("Cars")
for image in cars.images(where={"status": "pre_annotated"}):  # typées, paginées à la demande
    print(image.filename, image.max_confidence)
with cars.batch() as batch:  # plusieurs images par requête
    batch.predict("a.jpg", Box("car", 10, 20, 120, 80, confidence=0.9))
cars.export("coco", to="cars.zip")  # écrit sur le disque au fil de l'eau
```

Le client couvre chaque point d'accès et chaque option de l'API, avec des
réponses typées, des nouvelles tentatives, des imports qui reprennent, des
erreurs typées et un `AsyncClient` qui a les mêmes méthodes ; `VFExporter` écrit n'importe quel format d'export
sur la machine qui détient les données ; voir [docs/guides/python-sdk.md](docs/guides/python-sdk.md). Chaque point d'accès
figure dans le schéma OpenAPI, consultable sur `/api/v1/docs` d'un serveur en
marche, et dans [docs/api/](docs/api/index.md).

## L'utiliser depuis un agent LLM (MCP)

[`visiofirm-mcp`](https://github.com/OschAI/visiofirm-mcp) ([PyPI](https://pypi.org/project/visiofirm-mcp/))
relie Claude Code, Codex, Claude Desktop et d'autres clients MCP à un serveur
VisioFirm : un agent peut lister des images, proposer des annotations,
segmenter, réviser, gérer les projets et exporter, en langage courant. C'est un petit paquet séparé ; la
machine de l'agent n'a besoin que de [uv](https://docs.astral.sh/uv/) :

```bash
uvx visiofirm-mcp --version
```

Dans VisioFirm, ouvrez **Settings → Assistant & MCP**, activez **MCP: use your own
agent** et cliquez sur **Connect** à côté de votre agent : il
reçoit son propre jeton révocable. Ses annotations arrivent comme des
prédictions, et toute action destructive attend votre accord. Voir
[MCP](docs/guides/mcp.md) (en anglais).

## Pour une équipe

Une installation sur un portable n'a besoin de rien de plus. Quand plusieurs
instances partagent les données, utilisez PostgreSQL :

```bash
pip install -U 'visiofirm[postgres]'
export VISIOFIRM_DATABASE_URL='postgresql+psycopg://visiofirm:secret@localhost/visiofirm'
visiofirm serve
```

Le schéma est créé et mis à jour au démarrage. `docker compose --profile
postgres up` lance un serveur configuré ainsi. Le déploiement derrière nginx,
la montée en charge des processus et les mises à jour sont décrits dans
[docs/deployment/](docs/deployment/index.md).

## Documentation

La documentation est en anglais.

| Vous voulez | À lire |
|---|---|
| Regarder plutôt que lire | [Tutoriels vidéo](docs/videos.md) |
| Annoter quelque chose aujourd'hui | [Prise en main](docs/getting-started.md) |
| Demander plusieurs sortes d'annotation à la fois | [Tâches et projets multi-tâches](docs/guides/tasks.md) · [Types d'annotation](docs/guides/annotation-types.md) |
| Ajouter des attributs aux objets | [Attributs](docs/guides/attributes.md) |
| Annoter des poses, polylignes ou points | [Points clés et squelettes](docs/guides/keypoints.md) |
| Importer des données | [Import](docs/guides/importing.md) · [Explorateur d'images](docs/guides/image-browser.md) |
| Laisser un modèle faire le premier passage | [Pré-annotation par IA](docs/guides/pre-annotation.md) · [Modèles](docs/guides/models.md) · [Passages et évaluation](docs/guides/evaluation.md) |
| Annoter des vidéos | [Vidéo](docs/guides/video.md) |
| Étiqueter chaque pixel | [Segmentation sémantique](docs/guides/semantic-segmentation.md) |
| Transcrire le texte des images | [Projets OCR](docs/guides/ocr.md) |
| Annoter en 3D | [Boîtes 3D à partir d'une photo](docs/guides/three-d.md) · [Nuages de points et maillages 3D](docs/guides/three-d-scenes.md) |
| Annoter une image plusieurs fois, comparer, discuter | [Plusieurs annotateurs](docs/guides/multiple-annotators.md) |
| Répartir le travail d'une équipe et le relire | [Équipes, files et relecture](docs/guides/teams-and-review.md) |
| Exporter les données | [Export](docs/guides/exporting.md) |
| Régler l'affichage, configurer un projet | [Réglages](docs/guides/settings.md) |
| Sécuriser votre compte | [Sécurité du compte](docs/guides/account-security.md) |
| Demander à un modèle ou à un agent d'annoter | [Assistant](docs/guides/assistant.md) · [MCP](docs/guides/mcp.md) |
| Versionner un jeu de données | [Versions de jeux de données](docs/guides/versions.md) |
| Chercher une information | [FAQ](docs/faq.md) · [Glossaire](docs/glossary.md) · [Ligne de commande](docs/cli.md) |
| Le piloter depuis un script | [SDK Python](docs/guides/python-sdk.md) · [API REST](docs/api/index.md) |
| Le faire tourner pour une équipe | [Déploiement](docs/deployment/index.md) · [Sécurité](docs/security.md) |
| Modifier le code | [Architecture](docs/architecture.md) · [Contribuer](docs/contributing.md) |

## Communauté et support

- **Tickets** : signalez un bug ou demandez une fonctionnalité [ici](https://github.com/OschAI/VisioFirm/issues).
- **Sécurité** : voir [SECURITY.md](SECURITY.md).

## Feuille de route

- Un stockage objet pour les médias, pour que les réplicas n'aient pas besoin d'un volume partagé.
- Des boîtes 3D à partir de paires stéréo, en plus du modèle de profondeur sur une seule photo et des nuages de points.

## Licence

Apache 2.0. Voir [LICENSE](LICENSE).

VisioFirm utilise des logiciels et des modèles tiers, sous leurs propres licences :

| Projet | Utilisé pour | Licence |
|---|---|---|
| [SAM 2](https://github.com/facebookresearch/sam2) | segmentation en un clic, propagation vidéo | Apache 2.0 et BSD 3-Clause |
| [Hugging Face Transformers](https://github.com/huggingface/transformers) | exécution de SAM 2.1, Grounding DINO, RT-DETRv2, CLIP | Apache 2.0 |
| [RT-DETRv2](https://github.com/lyuwenyu/RT-DETR) | détection à classes fixes (COCO) | Apache 2.0 |
| [Ultralytics](https://github.com/ultralytics/ultralytics) (extra optionnel) | YOLO, YOLOE, YOLO-World | AGPL-3.0 |
| [Grounding DINO](https://github.com/IDEA-Research/GroundingDINO) | détection à vocabulaire ouvert | Apache 2.0 |
| [OpenAI CLIP](https://github.com/openai/CLIP) | propositions de classification | MIT |
| [EoMT](https://github.com/tue-mps/eomt) | segmentation sémantique | MIT |
| [UperNet ConvNeXt-T](https://huggingface.co/openmmlab/upernet-convnext-tiny) | segmentation sémantique | MIT |
| [SegFormer-B0](https://huggingface.co/nvidia/segformer-b0-finetuned-ade-512-512) | segmentation sémantique | NVIDIA, non commerciale |
| [MoGe](https://github.com/microsoft/MoGe) | profondeur monoculaire pour la 3D (code intégré) | MIT ; poids selon leur fiche de modèle |
| [EfficientSAM3](https://github.com/SimonZeng7108/efficientsam3) (optionnel) | segmenteur alternatif | SAM License |

## Citation

```bibtex
@misc{ghazouali2025visiofirm,
    title={VisioFirm: Cross-Platform AI-assisted Annotation Tool for Computer Vision},
    author={Safouane El Ghazouali and Umberto Michelucci},
    year={2025},
    eprint={2509.04180},
    archivePrefix={arXiv},
    primaryClass={cs.CV}
}
```

Développé par [Safouane El Ghazouali](https://github.com/safouaneelg). S'il
vous est utile, une étoile aide d'autres personnes à le trouver.
