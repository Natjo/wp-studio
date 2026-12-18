# Configuration par site

Ce fichier concerne le fonctionnement développeur actuel. Le [parcours client cible](AGENCY-CLIENT-DELIVERY.md)
prévoit une configuration importée automatiquement, avec les destinations et droits
maîtrisés côté agence ; aucun fichier technique à remplir par le client.

Première étape de la préparation au multisite : chaque copie locale dispose d’un
fichier privé `.local/<instance>/site.json`. Il contient son identité et sa
destination Cloudflare, sans jeton, mot de passe ou clé de signature.

```json
{
  "version": 1,
  "id": "lonsdale-starter-2027",
  "name": "Lonsdale",
  "subtitle": "Starter 2027",
  "instance": "starter-validated",
  "cloudflare": {
    "account_id": "11d475abe52fc8fef72ce22d84c2dfee",
    "worker_name": "wpstudio-starter-4c8ef29e",
    "media_bucket": "wpstudio-demo-4c8ef29e-media",
    "public_origin": "https://wpstudio-starter-4c8ef29e.natjo.workers.dev"
  }
}
```

`instance` doit correspondre au nom du dossier local. `id` identifie le projet
Studio ; il ne remplace pas l’identifiant du paquet technique signé. L’URL
publique est une origine HTTPS sans chemin, identifiant, port ou paramètres ;
sur `workers.dev`, son premier label doit correspondre au Worker. Les noms et
identifiants sont validés et les champs inconnus sont refusés. Les configurations
par lien symbolique sont refusées. Ce fichier ne crée aucune ressource Cloudflare
et ne change ni DNS, ni facturation, ni autorisations du compte.

Au premier accès au projet existant, Studio matérialise sa configuration sans
modifier le reçu actif, les anciennes releases, WordPress ou la destination en
ligne. Une configuration existante n’est jamais réécrite automatiquement. Les
valeurs historiques centralisées servent uniquement de migration et de
compatibilité pour les anciens bundles et les fixtures locales. Une autre copie
sans configuration explicite ne peut pas publier ou restaurer à distance.

L’export embarque un snapshot de cette configuration dans le manifeste audité.
Wrangler, R2, les réglages de zone, les liens externes et les libellés d’interface
utilisent la destination du projet. Les archives sont auditées avec leur propre
snapshot ; publication et restauration exigent aussi son identité et sa
destination concordantes avec la configuration locale. Changer une destination
ne retargete donc jamais un ancien reçu. Le cache de préparation inclut la
configuration. Les associations Cloudflare restent locales au projet et sont
également séparées lors d’un changement de compte.

La migration a été vérifiée sur le site actuel sans changer son reçu actif :
`.local/site-configuration-migration.json`. Les tests du second site utilisent
uniquement des fichiers temporaires et des appels Cloudflare simulés : ils
vérifient sa configuration Wrangler, son compte, son bucket, ses zones et le refus
d’une release rattachée à une autre destination. Aucun deuxième Worker ou bucket
n’est provisionné et aucun site n’est déployé pendant cette étape.

Le [registre et le sélecteur multisite](MULTISITE.md) utilisent maintenant cette
configuration, avec tâches et profils WordPress distincts. L’[ajout/import depuis l’interface](ADDING-SITE.md) est disponible pour les paquets
initiaux signés v2. L’exporteur reste celui du starter validé : la séparation
de configuration n’ajoute pas encore la compatibilité avec tous les thèmes ou
dépôts WordPress. Chaque site doit disposer de destinations dédiées, vérifiées par
le registre avant activation.


Les [paquets de livraison v2](DELIVERY-PACKAGES.md) génèrent un second format local :
`version: 2`, `mode: "managed"`, `instance` et `delivery`. Ce format reprend la
 description portable signée ; il ne possède ni compte Cloudflare, ni Worker,
ni bucket. Le registre vérifie son rattachement au reçu et l’empreinte de sa
 description. Le site développeur conserve son format local 1 et ses réglages.


## Boutons d’environnement

Les champs optionnels `environment` et `environments` définissent les boutons
sous le sélecteur. Valeurs admises : `local`, `preprod`, `recette`, `prod`. Aucun
bouton n’est déduit de l’URL ou ajouté par défaut si la configuration ne le déclare
pas. Le site actuel déclare uniquement :

```json
{
  "environment": "local",
  "environments": { "local": "lonsdale-starter-2027" }
}
```

Chaque valeur de `environments` est l’ID d’un site déjà installé et enregistré.
La cible doit déclarer l’environnement correspondant et la même table de
correspondance pour apparaître parmi les boutons d’un autre environnement.
Une cible absente ou non configurée n’est pas affichée. Les copies reliées sont
regroupées sous une seule entrée du sélecteur de site ; les boutons utilisent le
changement de projet vérifié existant, avec verrou pendant une opération.
Leurs copies WordPress, destinations et historiques restent indépendants.
Aucun libellé seul ne redirige une publication ni ne provisionne une ressource.
Les descriptions de livraison signées peuvent reprendre ces champs optionnels.

Le test temporaire `tests/multisite-server.py --environments` et
`tests/environments-browser.mjs` valide Local → Prod → Local, une seule entrée de
site et l’absence des boutons non déclarés. Le registre et la publication du
site réel restent inchangés.
