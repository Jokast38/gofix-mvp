# VISION – entraînement continu (n8n + trainer)

Le modèle VISION s'améliore chaque semaine avec les photos que les **experts GoFix** ont étiquetées.
Rien ne passe en production sans qu'un modérateur l'active dans le back-office.

```
Client : photo + description ──► analyse (modèle actif + texte)
        └─ pas concluant ? ──► « Demander l'avis d'un expert »
Expert GoFix (back-office, onglet VISION) : métier + problèmes visibles + message au client
        └─ si le client a accepté : photo + description anonymes ──► données d'entraînement
                                    (1 photo d'expert sur 5 est mise de côté : « photos de contrôle »)
Machine d'entraînement (chaque dimanche 2 h, n8n) :
  1. récupère les photos étiquetées (API /ml/vision, jeton secret)
  2. s'il y en a assez de nouvelles : entraîne EN PARALLÈLE MobileNetV3 + EfficientNet-B0 + le modèle texte
  3. compare sur les photos de contrôle GoFix, avec et sans le texte
  4. si le meilleur bat le modèle actif : l'envoie comme « candidat »
Modérateur (onglet VISION > Modèles) : compare, active, ou revient en arrière en un clic
```

## Pourquoi une machine à part
Le serveur Algérie Télécom n'a ni GPU ni AVX-512 : entraîner dessus ralentirait l'application pendant des heures.
L'entraînement tourne sur n'importe quel PC ou serveur avec Docker (8 cœurs et 16 Go conseillés).
Seul le petit conteneur `vision` (lecture du modèle, environ 300 Mo de RAM) tourne sur le serveur de production.

## 1. Côté serveur GoFix (production)
Dans le `.env` du serveur :
```
VISION_ML_TOKEN=<long secret>      # python -c "import secrets; print(secrets.token_urlsafe(48))"
VISION_SERVICE_URL=http://vision:8000
```
Puis :
```
docker compose --profile vision up -d --build vision backend
docker compose exec backend python -c "import urllib.request;print(urllib.request.urlopen('http://vision:8000/health').read().decode())"
```
Nginx : la route `/api/v1/ml/vision/models` accepte 160 Mo (modèles envoyés par la machine d'entraînement,
voir `deploy/nginx/conf.d/gofix.conf`). Sur le serveur AT, faire la même chose dans le site aaPanel qui est devant
(`client_max_body_size 160m;` sur cette route), sinon l'envoi échoue avec l'erreur 413.

`/health` indique les instructions du processeur (`avx`, `avx2`). Si le conteneur `vision` ne démarre pas sur le
serveur AT, l'application continue avec l'analyse du texte : rien ne casse pour les clients.

Créez au moins un compte **Expert VISION** : back-office > Utilisateurs > Créer un compte > Collaborateur > rôle
« Expert VISION ». Ce rôle ne voit que l'onglet VISION.

## 2. Machine d'entraînement
```
cd ml
cp training.env.example training.env      # remplir : URL de l'API, même jeton que VISION_ML_TOKEN, deux secrets
python vision/prepare.py fetch && python vision/prepare.py build   # jeu public (une fois, voir vision/README.md)
docker compose -f docker-compose.training.yml --env-file training.env up -d --build
```
Ouvrir n8n sur http://localhost:5678, créer le compte propriétaire, puis importer le workflow :
```
docker compose -f docker-compose.training.yml --env-file training.env exec n8n n8n import:workflow --input=/workflows/vision-training.json
```
Dans n8n, ouvrir « GoFix VISION – entraînement continu » et l'**activer** (interrupteur en haut à droite).
Le bouton « Execute workflow » lance un entraînement tout de suite, même sans nouvelles photos.

Réglages (`training.env`) :
- `VISION_MIN_NEW` (50) : nouvelles photos d'experts nécessaires pour relancer un entraînement chaque semaine.
- `VISION_EPOCHS` (15) : passes d'entraînement.
- `MAX_PARALLEL` (2) : modèles entraînés en même temps (environ 3 Go de RAM chacun).
- `MIN_HOLDOUT` (30) : photos de contrôle GoFix nécessaires pour comparer les modèles sur des photos réelles ;
  en dessous, la comparaison se fait sur le test public, moins représentatif.

Suivi : `docker compose -f docker-compose.training.yml --env-file training.env logs -f trainer`,
ou l'historique d'exécutions dans n8n.

## Données et vie privée
- La machine d'entraînement ne reçoit que les photos que les clients ont **accepté** de partager : sans nom, sans
  identifiant, et la description est nettoyée (numéros de téléphone et e-mails masqués).
- Si un client supprime son analyse ou son compte, la photo disparaît de l'API et la machine d'entraînement la
  supprime à la synchronisation suivante.
- Les photos de contrôle ne servent jamais à l'entraînement : elles mesurent les modèles sur de vraies photos GoFix.
- Le jeton `VISION_ML_TOKEN` donne accès à ces photos : ne le mettez jamais dans git, une capture ou un message.
