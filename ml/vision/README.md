# VISION V2 – jeu d'entraînement

Outil hors application : il prépare les images qui serviront à entraîner le modèle de reconnaissance de VISION V2.
Rien ici n'est déployé sur le serveur, et les images (`data/`) ne vont jamais dans git.

## Fichiers
- `taxonomy.py` : la liste des problèmes reconnus (27, en FR/EN/AR), chacun relié à un métier de l'app.
  **Brouillon à valider par GoFix.** Le champ `safety` force l'affichage du bandeau de sécurité.
- `sources.py` : les jeux de données publics retenus, et la correspondance entre leurs classes et nos problèmes.
- `prepare.py` : téléchargement, contrôle des licences, fusion, rapport, archive pour Colab.
- `train.py`, `train_colab.ipynb`, `predict.py` : entraînement, notebook Google Colab, utilisation du modèle.

## Utilisation
```
cd ml/vision
pip install -r requirements.txt

# Roboflow : créer un compte gratuit sur roboflow.com, copier la clé API (Settings → API Keys)
# puis la mettre dans l'environnement de la session (jamais dans un fichier du dépôt) :
$env:ROBOFLOW_API_KEY = "..."        # PowerShell
export ROBOFLOW_API_KEY=...          # bash

python prepare.py fetch      # télécharge et contrôle la licence de chaque source
python prepare.py preview    # 12 photos par classe de chaque source -> data/preview/index.html
python prepare.py build      # construit data/dataset/ et affiche le rapport
python -m pytest -q          # tests de l'outil (hors ligne)
```

## Ce que fait l'outil
- **Licences** : seules CC BY, CC0, domaine public, MIT et Apache 2.0 sont acceptées. Les licences NC (non commerciale),
  ND, SA et privées sont refusées et la source n'est pas gardée. La licence est lue dans l'API Mendeley, l'API Roboflow
  ou le README de l'export Roboflow.
- **Étiquettes** : une classe absente de `sources.py` n'est jamais devinée. Ses images sont écartées et listées
  dans le rapport, pour qu'une personne décide après avoir regardé les planches de `preview`.
  Les sources « candidates » de `sources.py` n'ont aucune correspondance tant que personne ne les a vues.
- **Nettoyage** : les copies augmentées de Roboflow et les images identiques entre sources sont retirées.
  Chaque image est réduite à 640 px et ré-encodée en JPEG sans métadonnées.
- **Équilibre** : `max_per_label` limite ce qu'une grosse source apporte à un problème.

## Résultat (`data/dataset/`)
- `images/<source>/…jpg` et `manifest.csv` : une ligne par image, plusieurs problèmes possibles (`labels`, séparés par `|`).
- `report.md` : images par problème face aux objectifs (200 minimum, 500 pour une bonne précision), sources refusées,
  classes à relier.
- `CREDITS.md` : attribution exigée par CC BY, à reprendre dans l'écran « Crédits » de l'app quand le modèle sortira.

## Entraîner le modèle
Modèle : MobileNetV3-Large (torchvision, licence BSD), une probabilité par problème, plusieurs problèmes possibles par photo.
Choisi pour tourner sur un processeur sans GPU (serveur AT) et, plus tard, sur le téléphone.

- **Google Colab (conseillé, environ 20 min sur GPU)** : `python prepare.py pack`, déposer `data/gofix_vision.zip` dans
  Google Drive sous `GoFix/vision/`, ouvrir `train_colab.ipynb` dans Colab, choisir un GPU T4, *Tout exécuter*.
- **Sur le PC (2 à 3 h sans GPU)** : `pip install -r requirements-train.txt` puis `python train.py --out runs/v1`.

Résultat dans `runs/<version>/` :
- `model.onnx` (environ 17 Mo) et `labels.json` (problèmes, seuils, problèmes activés, prétraitement) ;
- `metrics.md` : précision et rappel par problème sur des photos de test, en français ;
- `best.pt` : poids PyTorch, pour reprendre l'entraînement avec les photos GoFix.

Règles de prudence, appliquées automatiquement :
- Le seuil de chaque problème est choisi pour que le modèle ait raison au moins 4 fois sur 5 quand il le propose.
- Un problème trop peu fiable est exporté **désactivé** : l'app garde alors l'analyse du texte pour lui.

`predict.py` montre comment utiliser le modèle avec onnxruntime seul, sans PyTorch : c'est la référence pour le
futur conteneur serveur. Il prépare les images exactement comme l'entraînement ; un test le vérifie.

## Ajouter les photos GoFix
Les photos VISION avec accord (`vision_dataset`) et celles des pros partenaires s'ajoutent comme source `local`
(un dossier par problème), voir l'exemple commenté dans `sources.py`.
