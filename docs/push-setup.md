# Notifications push – mise en place

Le serveur envoie déjà les push via le service Expo (`backend/app/services/push.py`, option `push_notifications`).
Il reste à donner à l'application le droit de recevoir des push sur Android et iOS.
**Aucune clé ne doit être commitée** : `google-services.json` et les clés de compte de service sont dans `.gitignore`.

## 1. Projet Expo (fait)
`mobile/app.json` contient `extra.eas.projectId` (projet `@jokast38/gofix`).

## 2. Android : Firebase Cloud Messaging (FCM V1)
1. [Console Firebase](https://console.firebase.google.com) → créer (ou ouvrir) le projet → ajouter une application Android avec le package **`dz.gofix.app`**.
2. Télécharger **`google-services.json`**, puis le fournir à EAS comme variable de type *fichier* :
   - tableau de bord expo.dev → projet gofix → *Environment variables* → *Add* → nom **`GOOGLE_SERVICES_JSON`**, type **File**, visibilité *Secret*, environnements development / preview / production ;
   - ou en local, déposer le fichier dans `mobile/google-services.json` (ignoré par git).
   `mobile/app.config.js` l'utilise automatiquement ; sans ce fichier l'app se construit quand même, sans push Android.
3. Firebase → Paramètres du projet → *Comptes de service* → **Générer une nouvelle clé privée** (fichier JSON).
4. Envoyer cette clé à EAS (elle sert à Expo pour relayer les push vers Google) :
   ```
   cd mobile
   npx eas-cli@latest credentials
   ```
   Android → production → Google Service Account → *Manage your Google Service Account Key for Push Notifications (FCM V1)* → *Upload a new service account key*.
   Supprimer ensuite le fichier JSON de l'ordinateur (ou le ranger hors du projet).

## 3. iOS : APNs
Nécessite un compte Apple Developer (99 $/an). Au premier `eas build -p ios`, EAS propose de créer la clé APNs : accepter.

## 4. Construire l'application
Expo Go ne reçoit pas les push sur Android : il faut un build.
```
cd mobile
npx eas-cli@latest build -p android --profile development   # APK de test, puis : npx expo start --dev-client
npx eas-cli@latest build -p android --profile preview       # APK qui pointe vers gofix-digital.dz
```

## 5. Tester
Application → **Compte → Notifications sur ce téléphone** → *Activer*, puis **Tester** : une notification arrive en quelques secondes.
Si le bouton répond « téléphone pas encore inscrit », vérifier les étapes 2 à 4 (ou l'option `push_notifications` dans l'admin).

## Quand un push est-il envoyé ?
Pour chaque notification de l'application, sauf celles marquées « in-app seulement » dans le code :
nouvelle demande (pro), demande acceptée/refusée (client), devis reçu, nouveau message, rappel de rendez-vous,
intervention terminée, avis reçu, rappel de relance PRO AI, paiement confirmé, abonnement (rappel / fin), décision de litige.
