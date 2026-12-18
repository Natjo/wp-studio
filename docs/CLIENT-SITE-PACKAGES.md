# Paquets de sites clients natifs — format 3

Le format historique v1/v2 reste limité au starter épinglé. Le format 3 permet
une copie WordPress native avec un thème et un cœur distincts, sans détourner
l’identité du starter. Il contient le cœur WordPress, le thème actif et son
parent, les extensions actives retenues, les médias, une base nettoyée et la
configuration de livraison. Chaque fichier est indexé et le manifeste est signé
par la même clé agence approuvée que les autres paquets.

## Capture agence

```sh
python3 scripts/export_native_site.py \
  --source /chemin/du/site \
  --container nom-du-conteneur-wordpress \
  --name 'Nom du site' --site-id nom-du-site \
  --public-origin https://site.example
```

Cette commande lit le projet et effectue des requêtes SQL en lecture seule dans
son conteneur WordPress existant. Aucun `make init`, arrêt de service, build,
nettoyage ou changement de configuration n’est effectué sur la source. Le
conteneur doit monter exactement le répertoire `web` de ce projet. Le worktree
courant est capturé, y compris ses modifications non commitées ; le commit Git
sert de provenance, et non de garantie que le worktree est propre.

Une copie privée temporaire reçoit un moteur natif. Le nettoyage y supprime
comptes, sessions, commentaires et options hors politique, ainsi que les clés
de licence et de services externes. Les contenus, traductions, ACF et médias
restent dans l’archive privée, y compris les contenus non publiés. Le paquet
n’est jamais un artefact public à envoyer sur un CDN.

L’identité du projet est conservée dans `.local/source-projects/`, hors du dépôt
source, pour éviter de créer un nouveau site à chaque export. Les fichiers sont
comparés à nouveau avant de valider la capture. L’empreinte éditoriale SQL
ignore les battements d’édition, sessions et caches qui peuvent évoluer pendant
une capture, sans lancer WordPress sur la source.

Les paquets signés et vérifiés sont placés dans `.local/packages/`. Les
captures échouées restent privées pour diagnostic ; elles ne sont pas déclarées
comme des paquets prêts. Un export complet d’Andera représente environ 600 Mio
avant compression et inclut les originaux et variantes des médias.

## Installation dans Studio

**Menu des sites → Ajouter un site → Choisir un paquet** accepte les formats
v2 et v3. Les contrôles de signature, chemins, fichiers privés, bibliothèques
natives, tailles et contenu du cœur s’appliquent avant tout démarrage. Aucun
chemin d’exécutable ni commande shell ne provient du paquet. Le profil impose
PHP 8.3 et le préfixe SQL original, avec une base et des identifiants locaux
neufs. Le cœur fourni ne remplace jamais celui d’un autre projet ni le moteur
PHP/MariaDB embarqué.

Le site est en **mode géré** : WordPress et sa prévisualisation sont disponibles,
mais la publication directe Cloudflare et les évolutions techniques du starter
sont désactivées. Un paquet d’évolution générique et le service agence doivent
être raccordés avant de proposer ces opérations pour ce profil.

La garde locale `studio-site-local.php` bloque les courriels et les appels HTTP
sortants autres que localhost. Les services de traduction automatique et les
licences ne sont pas activés sur cette copie. Les plugins qui cachent l’adresse
de connexion ou limitent les tentatives (`wps-hide-login`, `wps-limit-login`)
sont exclus de la copie livrée, sans être désactivés sur la source.

## Périmètre et vérifications

Premier cas réel : Andera Partners, WordPress 7.1.5, PHP 8.3, thème
`anderapartners`, ACF Pro et WPML, préfixe SQL `ndr_`. Le nom de référence demandé
pour cette livraison est `https://andera-studio.code`. Cela ne modifie ni DNS,
certificats ni fichier hosts : la prévisualisation du moteur reste son adresse
loopback propre au site.

Les installations multisite WordPress, sous-répertoires et mu-plugins source
personnalisés ne sont pas acceptés sans analyse. Une compatibilité universelle
avec tous les sites et extensions n’est pas déclarée.

Tests : `tests/test_native_package.py` pour les signatures, profils, fichiers
interdits et empreintes ; `tests/client-site-cycle.py --package CHEMIN` pour
l’import réel sur une instance temporaire, sans enregistrement dans le registre
réel ni déploiement. La preuve locale est
`.local/andera-package-verification.json`. Les fichiers WordPress s’exécutent
sous le compte macOS local, suivant les mêmes conditions de confiance que le
[moteur natif](NATIVE-RUNTIME.md).
