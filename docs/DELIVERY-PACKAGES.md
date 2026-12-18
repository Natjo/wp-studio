# Paquets de livraison signés

Le paquet initial `.wpstudio` accepte désormais un **format 2**, qui ajoute
`config/delivery.json` aux fichiers déclarés dans son manifeste signé. Sa taille
et son SHA-256 sont vérifiés comme ceux du code, des médias et de la base nettoyée.
Le format 1 reste accepté ; les paquets techniques restent au format 1.

La description contient seulement l’agence, la référence d’un service connu,
l’UUID du projet, le nom et l’origine publique du site, le runtime et la politique
`membership-required-v1`. Le [contrat JSON](contracts/client-delivery.example.json)
est maintenant validé par `scripts/delivery_config.py`. Les champs inconnus,
secrets, rôles déclarés, destinations Cloudflare, URL de service arbitraires et
origines non canoniques sont refusés. Cette description ne contient ni jeton ni
droit de publication. Son UUID doit correspondre au manifeste et au WordPress
restauré.

## Préparation agence

Depuis une copie développeur munie de son `site.json` :

```sh
python3 scripts/studio_package.py export --instance starter-validated
```

L’export reprend automatiquement le nom, l’ID et l’origine du site dans une
description portable, avec les références `agency-main` et `studio-private-api`.
La configuration du compte, du Worker et du bucket reste sur le poste développeur.
La capture et le nettoyage du contenu suivent le mécanisme existant sur une copie
isolée ; l’export ne publie pas sur Cloudflare. Il peut arrêter brièvement le
WordPress source pour prendre une capture cohérente, puis le redémarre.

`--delivery-config /chemin/livraison.json` permet à l’agence de fournir une
 description conforme pour ce même UUID. `--legacy` demande explicitement un
ancien paquet sans description ; les deux options sont incompatibles. Une copie
historique non configurée conserve le comportement d’export format 1.

Pour ajouter une description à un paquet initial déjà vérifié, **sans démarrer
WordPress ni toucher au contenu source** :

```sh
python3 scripts/studio_package.py deliver \
  --package /chemin/initial.wpstudio \
  --delivery-config /chemin/livraison.json \
  --trusted-key /chemin/agence.public.pem \
  --signing-key /chemin/agence.private.pem
```

Cette commande agence vérifie l’ancien paquet, ajoute la description et produit
un nouveau paquet signé avec un nouvel identifiant dans `.local/packages`.
L’original reste inchangé. Le résultat est vérifié avant d’être exposé : une clé
privée ne correspondant pas à la confiance demandée ne produit pas de livrable.
Cette opération conserve le snapshot éditorial de l’ancien paquet ; elle ne
capture pas les modifications WordPress réalisées depuis son export.

La clé privée est explicite et ne se trouve jamais dans l’archive. Les clés locales
`agency-test` du prototype ne constituent pas encore un trousseau de distribution
client en production.

## Import et configuration automatique

```sh
python3 scripts/studio_package.py import \
  --package /chemin/livraison.wpstudio \
  --trusted-key /chemin/agence.public.pem
```

Pour le format 2, l’instance locale est dérivée de l’UUID du projet. `--instance`
permet un choix explicite pour les outils développeur et les tests. Une instance
existante n’est jamais écrasée. Pour un ancien paquet format 1, l’instance doit
être fournie explicitement et aucune configuration cliente n’est inventée.

Avant de créer la cible ou démarrer un conteneur, Studio vérifie la confiance,
la signature, tous les fichiers, la description et les versions compatibles.
L’import crée ensuite ses propres comptes et secrets locaux, restaure WordPress,
vérifie sa révision et son UUID et écrit un reçu d’import validé. Un échec conserve
uniquement la copie isolée pour diagnostic et arrête ses services.

Le `site.json` généré est au **format local 2**, en mode `managed`, avec une copie
de la description portable et le nom de l’instance locale. Il n’a pas de section
`cloudflare`. Le reçu conserve une empreinte de la description ; le registre
refuse une configuration modifiée ou rattachée à un autre import. Il refuse aussi
un projet déjà enregistré, même si son nom local diffère.

Le parcours **[Ajouter un site](ADDING-SITE.md)** est maintenant disponible dans
l’application : choix du paquet, vérification, confirmation, installation puis
enregistrement automatique. Un projet déjà installé est ouvert sans réimporter
sa base. Les commandes CLI restent disponibles pour les outils agence.

## Mode géré préparatoire

Le nom, l’adresse publique, WordPress local et la prévisualisation sont disponibles
sans demander au client de renseigner la configuration technique. Dans l’app, la
navigation Cloudflare est masquée pour ce site et la publication indique qu’une
activation agence est nécessaire. Le code serveur bloque également publication,
restauration et réglages Cloudflare directs : aucun repli sur la connexion
Wrangler du poste, même si celle-ci existe.

Le rafraîchissement ne contacte pas l’origine déclarée pour prétendre vérifier une
publication sans reçu du service agence. Les historiques développeur locaux ne
sont pas considérés comme un historique client autorisé.

Le service agence, ses sessions et ses autorisations restent à implémenter.
L’application actuelle conserve son runtime et ses clés de développement ; ce
mode préparatoire n’est donc pas annoncé comme une distribution client sécurisée
complète. Le WordPress importé utilise encore le compte local administrateur du
prototype. Les [autres prérequis de livraison](AGENCY-CLIENT-DELIVERY.md) restent
applicables. Le site développeur existant conserve ses réglages et sa publication.

## Validation

Les tests couvrent ancien/nouveau format, falsification, mauvais projet, champs
interdits, clé de signature incorrecte, collisions et configuration automatique.
Le mode géré est testé contre les accès directs à Wrangler, R2 et aux zones.
Un parcours Chrome vérifie son affichage et le retour au projet développeur.

Un paquet initial historique réel a été reconditionné puis importé dans une copie
WordPress temporaire : nom « Starter kit », configuration automatique, même UUID,
HTTP local 200, aucune destination Cloudflare directe et paquet source inchangé.
La copie et ses volumes ont été supprimés ; elle n’a pas été enregistrée dans le
registre réel et aucune publication n’a été effectuée. Rapports :
`.local/delivery-package-validation.json` et `.local/delivery-import-verification.json`.
Ce paquet de validation ne représente pas un nouvel export du contenu actuel.
