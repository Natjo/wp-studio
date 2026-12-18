# Prototype Cloudflare public — phase 0

Prototype de test publié le 15 décembre 2026 :

- Site : <https://wpstudio-demo-4c8ef29e.natjo.workers.dev/>
- Actualités : <https://wpstudio-demo-4c8ef29e.natjo.workers.dev/actualites/>
- API : <https://wpstudio-demo-4c8ef29e.natjo.workers.dev/wp-json/wp/v2/news?per_page=2&page=1>

Le Worker `wpstudio-demo-4c8ef29e` et la base D1 du même nom sont dédiés à ce
prototype. Les ressources déjà présentes sur le compte n'ont pas été remplacées.
R2 a été activé par l'utilisateur le 16 décembre 2026 ; le prototype utilise son
stockage Standard avec quota inclus. Les données sont fictives,
le site est accessible publiquement ; `noindex` et robots.txt empêchent l'indexation
coopérative mais ne constituent pas une protection d'accès.

## Architecture effectivement testée

WordPress local rend les pages et fournit la réponse de référence pour une
projection publique strictement sélectionnée. Workers Static Assets héberge
les fichiers ; le Worker TypeScript répond à l'endpoint d'actualités en lisant D1.
WordPress et MariaDB ne sont pas utilisés pour servir le site distant.

Le Worker possède trois bindings : `ASSETS`, `PUBLIC_DB` et `PUBLIC_MEDIA`. Sa variable
`RELEASE_ID` sélectionne une projection immuable dans D1. Aucune base éditoriale,
aucun compte WordPress, secret Cloudflare ou dump MariaDB ne sont publiés.

Sur le site distant, les images sont servies depuis R2 par le Worker, sous des
URL avec hash. Le [cycle de nouvelle release et rollback incluant R2 est validé](MEDIA-RELEASES.md).
Le bucket reste privé. Forge n'a pas été modifié.

## Préparer et tester localement

Prérequis : Python 3.10+, Node 22+, Docker Compose et Chrome pour les tests navigateur.
Installer les dépendances verrouillées puis démarrer la fixture :

```sh
npm ci
python3 scripts/prototype.py up
npm run cloud:prepare -- --public-origin https://wpstudio-demo-4c8ef29e.natjo.workers.dev --media-storage r2
npm run cloud:test
npm run cloud:dev
```

Le serveur Workers local répond par défaut sur <http://127.0.0.1:8789/>.
`--instance` et `--port` sont disponibles dans `scripts/cloudflare.py`.
Les commandes `prepare`, `dev` et `test` utilisent explicitement D1/Workers en
mode local. Elles ne créent pas de ressource distante et ne nécessitent pas de
token Cloudflare. `test` arrête temporairement uniquement WordPress/MariaDB de
l'instance, puis relance les services initialement démarrés.

Wrangler 4.130.0 est verrouillé dans package-lock.json : cette version est
compatible avec le Node 22.17 installé sur ce poste. Le runtime local workerd
est 1.20260908.1 ; `compatibility_date` est donc fixé au 2026-09-08. Les mises à
jour de runtime et de dépendances nécessiteront une nouvelle validation.

## Contrat API pris en charge

```text
GET  /wp-json/wp/v2/news
HEAD /wp-json/wp/v2/news
```

Réponse : tableau d'actualités publiées, avec les en-têtes `X-WP-Total`,
`X-WP-TotalPages` et `X-Studio-Release`. La version avec slash final est acceptée.

| Paramètre | Contrat du prototype |
|---|---|
| `per_page` | Entier de 1 à 100, défaut 10 |
| `page` | Entier de 1 à 1 000 000, défaut 1 ; erreur si hors résultats |
| `order` | `asc` ou `desc`, défaut `desc` |
| `orderby` | `date`, `id` ou `title`, défaut `date` |
| `slug` | Un slug simple |
| `news_topic` | Un identifiant de thématique positif |
| `status` | Uniquement `publish` |
| `_fields` | Liste de champs de premier niveau du contrat, séparés par des virgules |

Champs publics : `id`, `date`, `date_gmt`, `modified`, `modified_gmt`, `slug`,
`status`, `type`, `link`, `title`, `content`, `excerpt`, `news_topic`, `acf`.
ACF est limité à `subtitle`, `image`, `related` et `panel` (`label`, `linked_news`).
Les IDs d'images restent des IDs WordPress ; l'endpoint REST des médias n'est
pas encore reproduit. Les images du HTML sont néanmoins servies normalement.

Ce sous-ensemble ne reproduit pas toute l'API WordPress : auteurs, métadonnées,
`_links`, recherche, filtres multiples, `_embed` et champs imbriqués ne sont pas
pris en charge. Les paramètres inconnus ou dupliqués sont refusés explicitement.
Les contenus protégés et relations vers des contenus non publics bloquent l'export.

Les erreurs utilisent les codes REST attendus (`rest_invalid_param`,
`rest_post_invalid_page_number`, `rest_no_route`) ; les messages ne prétendent
pas reproduire toutes les traductions WordPress. Les écritures retournent 405,
les routes inconnues 404 et une indisponibilité D1/release 503 sans détails SQL.

Les valeurs SQL sont liées aux requêtes préparées ; colonnes et sens de tri
proviennent de listes fixes. La projection utilise des tables indexées par release,
pas une copie des tables WordPress.

## Artefacts et publication

`prepare` reconstruit le statique et vérifie que l'état éditorial n'a pas changé
pendant la projection. La validation bloque champs supplémentaires, statuts privés,
relations interdites, URLs locales et secrets locaux connus. Elle valide également
le SQL généré et son idempotence avec SQLite avant initialisation D1 locale.

```text
.local/demo/cloud/
  current                         # Identifiant cf-… actif localement
  wrangler.local.json             # Aucun accès distant avec dev --local
  wrangler.remote.json            # Compte et D1 dédiés ; configuration de déploiement
  remote-resources.json           # Identifiants des ressources créées pour ce prototype
  test-report.json
  remote-test-report.json
  state/                          # D1 local persistant
  releases/cf-…/
    release.json
    projection.json               # Champs publics sélectionnés
    projection.sql                # Schéma et données publiques, jamais dans les assets
```

L'identifiant `cf-…` dépend du build statique, de la projection, du Worker et du
schéma. Toutes les lignes D1 comportent cet identifiant. Une nouvelle release
ajoute des lignes et ne remplace pas celles d'une release précédente. La sélection
active est liée à la version déployée du Worker, pas à une ligne globale mutable.

Après un nouveau `prepare` ciblant l'URL distante, synchroniser la configuration :

```sh
npm run cloud:remote-config
```

Cette commande lit les identifiants locaux déjà enregistrés, valide le bundle,
actualise `wrangler.remote.json` et ne déploie rien. Elle refuse une origine
différente. Les identifiants D1 et de compte ne sont pas des mots de passe,
mais restent dans `.local/` avec les artefacts spécifiques au compte.

La publication initiale a été réalisée après audit et tests locaux, avec les
commandes Wrangler officielles : création d'une seule base D1 en WEUR, vérification
`deploy --dry-run`, import SQL `d1 execute --remote`, puis `deploy`.
Pour une publication suivante, importer le `projection.sql` de la nouvelle release
dans la même D1 avant d'activer son Worker. Ne pas relancer la création de base,
réutiliser une configuration périmée ou déplacer des artefacts privés dans les assets.

L'authentification distante reste gérée par Wrangler ; aucun token n'est copié
dans les configurations du projet ou dans le Worker. `npm run cloud:account`
vérifie la connexion. Un déploiement réel reste une opération explicite.

## Vérification réellement effectuée

```sh
npm test
npm run cloud:test
npm run cloud:verify-remote
```

Résultats au 15 décembre 2026 :

- 22 tests unitaires : contrôles du statique, listes de champs, statuts privés,
  relations ACF imbriquées, secrets, échappement SQL, idempotence et isolation
  des deux releases dans SQLite, médias R2 et reprises après échec de publication.
- 10 comparaisons REST avec WordPress : réponses JSON des champs du contrat,
  pagination, totaux, tris, slug, filtres de thématiques et sélection de champs.
- 12 cas de paramètres invalides refusés, plus page hors limites, route utilisateurs
  absente, écriture refusée et réponse HEAD.
- Workers/D1 local : API et 13 routes HTML utilisables avec WordPress/MariaDB arrêtés.
- Déploiement initial : cinq actualités, deux thématiques, 13 routes et 21 fichiers
  publics. Après passage à R2 le 16 décembre : 19 fichiers Static Assets et deux
  images R2 actives, plus deux images conservées de la variante B. Les corps reçus
  correspondent aux SHA-256 du build.
- Chrome réel sur workers.dev : chargement des actualités 2 → 4 → 5, images et CSS
  présents, aucun doublon, exception JavaScript, cookie applicatif ou appel backend/tiers.
- Vérification distante répétée avec WordPress/MariaDB arrêtés, puis restauration
  de ces services locaux.

Le test HTTP utilise un user-agent Studio explicite. Le user-agent générique de
Python a reçu une erreur Cloudflare 1010 lors du premier contrôle distant ; les
requêtes Studio, curl et Chrome ont ensuite été vérifiées. Aucune règle de sécurité
du compte n'a été désactivée pour contourner ce refus.

L'import initial a traité 20 instructions SQL ; Cloudflare a rapporté 62 lignes
écrites et une base de 61 440 octets. Ce sont des observations de cette opération,
pas une estimation de coût ou de capacité pour des sites clients. Le site conserve
les règles statiques Cloudflare par défaut ; l'API répond `Cache-Control: no-store`.
Les optimisations et mesures contrôlées de cache/froid/chaud restent à réaliser.

## Points restant à prouver

Rétention, interruptions forcées, compatibilité du starter réel et isolation
multi-clients. Le [rollback du prototype avec Static Assets, D1 et R2 est désormais
vérifié](MEDIA-RELEASES.md) ; les optimisations de performance restent à mesurer.
Il n'y a pas d'application desktop, de service privé Studio ou de synchronisation.

Références : [Static Assets et bindings](https://developers.cloudflare.com/workers/static-assets/binding/),
[API D1](https://developers.cloudflare.com/d1/worker-api/d1-database/),
[commandes Wrangler](https://developers.cloudflare.com/workers/wrangler/commands/),
[tarification et quotas D1](https://developers.cloudflare.com/d1/platform/pricing/).
