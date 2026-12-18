# Publication du starter Lonsdale

Adaptateur indépendant pour le snapshot `8710d3561acef116ef8236d343e9607e8dc266dc`
de `Natjo/starterkit-lonsdale-2027`, importé depuis le paquet `.wpstudio`.
Le thème original, ses fichiers compilés et Forge ne sont pas modifiés.

## Comportement public

WordPress reste le moteur de rendu au moment du build. L'inventaire du plugin
wp-static est complété par les pages de pagination des hubs. L'export inclut
l'accueil, deux pages, cinq actualités, les archives de catégories et leurs
paginations, plus une page 404 et une recherche publique.

Les chunks JavaScript, CSS, polices, SVG et images du thème sont conservés.
Les sources TypeScript, fichiers map, assets admin, fichiers PHP, base SQL,
paquets et secrets restent hors du répertoire publié. Les commentaires de
source maps sont retirés des fichiers publics. Les liens internes, URLs de
ressources, URLs CSS, canoniques, données JSON-LD et empreintes des fichiers
sont contrôlés. Les scripts inline inconnus, ressources distantes, formulaires
non pris en charge et liens internes absents bloquent le build.

Le bloc `ParamsData`, qui contient une URL admin-ajax et un nonce, est retiré
uniquement si sa structure est reconnue et si aucun JavaScript exporté ne
référence cette variable. Les données SEO JSON-LD sont conservées. La CSP
est calculée sur le HTML final, avec des hashes pour les styles inline et
les données JSON-LD ; aucun script inline exécutable ou `unsafe-eval` n'est
nécessaire. Les annonces RSS sont retirées : le thème désactive déjà ces flux
avec une réponse 404.

La pagination AJAX existante continue de charger les pages HTML complètes.
Sans JavaScript, les liens paginés fonctionnent également. Le formulaire de
recherche du menu pointe vers `/recherche/?s=...`. Le Worker recherche dans
les titres et le texte du rendu public des huit pages et actualités publiées,
sans distinction de casse ou d'accent, avec tous les mots demandés. Une page
qui mentionne une actualité peut donc aussi apparaître dans les résultats.
Ce comportement remplace la recherche PHP et son AJAX ; il ne promet pas la
même pertinence que la recherche WordPress ni une recherche dans les brouillons.
Les requêtes sont bornées et les valeurs affichées sont échappées.

Les médias référencés dans le HTML public sont adressés par SHA-256 et servis
par le Worker depuis R2. Le Worker peut également servir les objets publics
retenus des autres releases dans ce même préfixe, afin qu’une page déjà ouverte
reste fonctionnelle après un rollback. Le nom, le type MIME et la taille sont
contrôlés ; aucun autre préfixe R2 n’est exposé. Les uploads non référencés ne sont pas publiés.
Le prototype réutilise le bucket privé de test `wpstudio-demo-4c8ef29e-media`,
sous le préfixe `starter/media/`, distinct des objets de la première fixture.
Aucun accès public au bucket ni aucun secret n'est nécessaire dans le thème.
Les anciennes clés ne sont pas supprimées automatiquement.

Le Worker expose uniquement les pages et fichiers déclarés dans son manifeste,
la recherche et les médias immuables du préfixe public dédié. Les routes wp-admin, REST et les fichiers
techniques répondent 404 ; Cloudflare refuse déjà `/wp-config.php` avec un
403 avant l’exécution du Worker. Les méthodes autres que GET/HEAD répondent 405.
Il ne contient aucun proxy vers WordPress et n'utilise pas D1 pour ce prototype.
La première fixture Cloudflare avec D1 reste indépendante.

## Commandes

```sh
python3 scripts/starter_cloud.py build --instance starter-validated
python3 scripts/starter_cloud.py audit --bundle CHEMIN_RELEASE
python3 scripts/starter_cloud.py dev --bundle CHEMIN_RELEASE
python3 scripts/starter_cloud.py verify --bundle CHEMIN_RELEASE --origin http://127.0.0.1:8791
node tests/starter-browser.mjs https://wpstudio-starter-4c8ef29e.natjo.workers.dev --remote --static --proxy=http://127.0.0.1:8791
python3 scripts/starter_release.py test --bundle CHEMIN_RELEASE
python3 scripts/starter_release.py publish --bundle CHEMIN_RELEASE
python3 scripts/starter_cloud.py verify --bundle CHEMIN_RELEASE
node tests/starter-browser.mjs https://wpstudio-starter-4c8ef29e.natjo.workers.dev --remote --static
```

Le build annonce le chemin de la release, également enregistré dans
`.local/starter-validated/starter-cloud/latest.json`. Une release est identifiée
par le contenu public et les versions techniques. Ses fichiers ne sont pas
réécrits lors d'une nouvelle tentative. L'audit contrôle également le Worker,
son entrée et la configuration Wrangler avant publication. Le script est
volontairement limité au compte, bucket et site de test dédiés.

`publish` exige un reçu de vérification locale et un test Chrome réussi pour cette release. Il transfère
les médias immuables, puis publie le Worker et ses Static Assets. Il enregistre
l’identifiant de version Cloudflare, vérifie le résultat distant et ne marque
la publication réussie qu’après ce contrôle. Un échec après le début du
déploiement déclenche une restauration de la dernière version vérifiée.
`verify` contrôle chaque page, chaque asset et chaque média, la CSP, les cookies,
les routes privées, les méthodes HTTP, la recherche et les réponses conditionnelles
R2. Le reçu distant n'est marqué vérifié qu'après réussite de ces contrôles.

Les paramètres `run_worker_first` et `html_handling: none` permettent au Worker
de servir exactement les routes déclarées et d'attacher les en-têtes lui-même,
conformément à la [documentation Cloudflare Static Assets](https://developers.cloudflare.com/workers/static-assets/binding/).
Les en-têtes ne reposent pas sur un fichier `_headers` :
[documentation des en-têtes](https://developers.cloudflare.com/workers/static-assets/headers/).
La date de compatibilité reste `2026-09-08`, prise en charge par la version de
Wrangler déjà épinglée dans le projet.

## Limites

C'est un site de démonstration `workers.dev`, avec `noindex, nofollow` et
`robots.txt` interdisant l'indexation. Le sitemap énumère les pages statiques.
Le contrôle des médias est volontairement borné aux références du HTML ;
un futur composant qui calcule ses URLs au runtime doit déclarer ses dépendances.
Le catalogue complet des modules du starter n'a pas été validé. Formulaires
métier, authentification visiteur, nouveaux endpoints, vidéos ou services tiers
nécessitent un audit et un adaptateur spécifiques.

L'index de recherche est embarqué dans cette version du Worker ; il sera
reconstruit à chaque publication. La synchronisation multi-utilisateur, la
mise à jour automatique des paquets, la distribution privée et l'interface
desktop restent des travaux distincts. Le rollback distant de la première fixture reste distinct du cycle du starter
décrit ci-dessous.

## Première validation du 16 décembre 2026

Site : https://wpstudio-starter-4c8ef29e.natjo.workers.dev/.
Release : `starter-9549de262c34877ffbc0`.
Version Worker : `3c52620f-9f00-4c2b-ae85-c39adaa5847d`.

Les 13 pages statiques, 150 assets et l'unique média réellement référencé
ont été comparés octet par octet aux fichiers audités. La recherche, le cache
conditionnel R2, HEAD, les refus d'écriture et les refus des routes privées
ont été vérifiés. Les 34 tests Python ont réussi. Les tests Chrome du Worker
local et du site distant ont confirmé les images, CSS, l'accordéon, la
pagination AJAX 2 → 2 → 1 et la recherche, sans exception JavaScript,
ressource manquante, cookie applicatif ou appel vers WordPress/tiers.

Les tests distants ont été exécutés avec WordPress et MariaDB de l'instance
`starter-validated` arrêtés. L'instance a ensuite été rétablie et sa révision
éditoriale est identique. Les preuves sont conservées dans :

- `.local/starter-validated/starter-cloud/deployment.json` ;
- le dossier de release contenant `remote-verification.json` et
  `backend-stopped-proof.json`.

L'état du déploiement est `deployed_verified`. Le site de la première fixture
et ses objets R2 restent distincts de cette publication.

## Publications et rollback du starter

```sh
python3 scripts/starter_release.py cycle
python3 scripts/starter_release.py history
python3 scripts/starter_release.py rollback --version ID_VERSION_WORKER
```

Chaque nouvelle release embarque un fichier `worker.ts` figé, contrôlé par son
hash. Restaurer une version ne dépend donc pas du code actuellement développé
dans Studio. Le Worker de la première publication a aussi été archivé avant
sa mise à jour ; cette version peut être restaurée via son reçu historique,
sans être recompilée avec le code actuel.

Les reçus immuables sont dans `starter-cloud/deployments/`. Un verrou local
empêche deux publications/rollbacks simultanés pour une instance. Le fichier
`deployment.json` distingue un déploiement en cours, une attente de validation,
une version vérifiée et une restauration nécessitant une intervention. Les
écritures du gestionnaire de versions remplacent ce fichier atomiquement.
Une indisponibilité pendant le transfert R2 ne change pas la version active ;
une erreur ou une réponse ambiguë après le début du déploiement déclenche le
rollback de la dernière version vérifiée. Si celui-ci échoue, l’état reste
`recovery_required` et l’erreur fournit l’identifiant à restaurer.

`cycle` sauvegarde le titre ACF d’accueil et l’image fictive dans un dossier
privé, construit B après une modification réelle de la copie WordPress, puis
restaure les fichiers et métadonnées locaux avant de tester les publications.
Le journal de sauvegarde et la comparaison de révision confirment cette
restauration. Les services WordPress/MariaDB sont arrêtés pendant les
vérifications distantes A → B → A et rétablis dans un bloc `finally`.
La copie agence `starter-demo` n’est pas modifiée.

Les tests Chrome et les comparaisons de hashes vérifient les pages, les titres,
les images, la recherche et la pagination de B puis de A. Après restauration,
le média propre à B doit encore être accessible. Aucun objet R2 n’est supprimé.
Cette compatibilité des médias vaut pour les versions à partir du nouveau
Worker ; la toute première version utilisait une liste limitée à ses propres
médias. Le cycle conserve les mêmes fichiers JS/CSS : il ne valide pas toutes
les situations de changement simultané du code frontend.

Un rollback Cloudflare restaure une version déjà publiée, sans annuler les
objets écrits dans R2 : [documentation Cloudflare des rollbacks](https://developers.cloudflare.com/workers/versions-and-deployments/rollbacks/).
Les ressources liées sont conservées et les anciennes versions restent
soumises à la rétention Cloudflare. La suppression des médias et le nettoyage
des releases demandent une politique de rétention distincte.

### Cycle distant validé le 16 décembre 2026

- A restaurée : `starter-f0cdc0f4b71372d6144c`.
- Version Worker A : `65f553d5-7948-44bd-b7a7-5ef99bc5a8f0`.
- B vérifiée : `starter-4a81b4d46d6d33e3fab9`.
- Version Worker B : `6d21a625-0092-4e0e-93d4-f0c5a9d244bb`.

Les deux versions ont passé la vérification complète des 13 pages, 150 assets,
de la recherche et de leur média R2. Chrome a validé B puis A avec WordPress
et MariaDB arrêtés. Le média spécifique de B est resté accessible après le
rollback. Les services locaux ont été rétablis et la révision éditoriale
initiale est conservée. Le journal est dans
`.local/starter-validated/starter-cloud/release-cycle-report.json` ; les reçus
des versions sont conservés dans le sous-dossier `deployments`.

43 tests Python passent, dont les cas de défaillance du fournisseur, version
non identifiée, validation distante échouée, restauration non confirmée,
verrou concurrent et attente de propagation. Un premier essai réel a aussi
exercé le chemin de récupération : A a été rétablie après un refus de
validation de B pendant la propagation. Le contrôle attend désormais à la
fois les octets attendus et l’identifiant du Worker, y compris pour un fichier
inchangé. Une vérification autonome ne modifie plus l’état de publication :
seul le gestionnaire sous verrou confirme une version active.

## Preload HTTP et Early Hints

Les nouveaux exports stockent les preloads dans le manifeste de chaque page.
Le Worker renvoie un header `Link` sur les réponses HTML 200, en GET et HEAD,
y compris la recherche. Les assets, redirections, routes privées et erreurs
ne reçoivent pas ces hints. Les releases déjà archivées restent inchangées.

La sélection provient du HTML final : au maximum deux feuilles CSS du `<head>`
sans condition de média, et deux polices WOFF/WOFF2 déjà déclarées en preload
par le thème. Les URL et leurs paramètres sont conservés pour réutiliser le
même téléchargement. Les polices utilisent `crossorigin` anonyme. Aucun
JavaScript, image responsive ou ressource externe n’est ajouté automatiquement.
Les liens conditionnels, désactivés, alternatifs ou portant
`data-do-not-generate-a-link-header` sont ignorés. Le header est limité à 2 Kio,
dédupliqué et audité contre les ressources présentes dans l’export.

Sur le starter actuel, les hints concernent `app.css`, `SequelSansLight.woff2`
et `SequelSansBook.woff2`. La vérification de publication contrôle aussi le
header reçu sur les pages du manifeste. Une reconstruction/publication depuis
Studio suffit à intégrer ce changement ; aucun déploiement n’a été déclenché
pour cette optimisation.

Cloudflare peut réutiliser les headers `Link` pour émettre une réponse 103
quand Early Hints est activé dans la zone du domaine : **Speed → Settings →
Content Optimization → Early Hints**. Le Worker ne fabrique pas lui-même de
réponse 103. Son émission dépend de Cloudflare et n’est pas garantie, notamment
quand le HTML est déjà disponible très rapidement. L’activation d’une zone
personnalisée et le 103 sur le domaine `workers.dev` de test n’ont pas été
validés. Voir la [documentation Cloudflare](https://developers.cloudflare.com/workers/examples/103-early-hints/).

Vérifications : tests Python de sélection, tests directs du Worker avec
`node --experimental-strip-types tests/starter-hints.mjs`, et contrôle HTTP
GET/HEAD sous Wrangler local à partir d’une copie du dernier export publié.
Preuve locale : `.local/early-hints-validation/verification.json`.

## Cache edge des médias R2

Les nouveaux exports activent **Workers Cache** sur un point d’entrée interne
`PublicMediaCache`, appelé uniquement pour les URL publiques de médias adressées
par SHA-256. Le routeur principal reste sans cache : le HTML, la recherche,
les redirections et les erreurs conservent leur comportement. Les assets du thème
restent servis par le binding Static Assets.

Les images valides gardent `Cache-Control: public, max-age=31536000, immutable`.
Le cache edge évite une nouvelle lecture R2 sur un HIT ; le cache navigateur
reste également actif. Une image modifiée obtient une nouvelle URL. Les objets
publics des autres releases restent accessibles pour les retours arrière.
Les réponses invalides ou absentes restent `no-store`.

Le cache est isolé entre versions de Worker (`cross_version_cache: false`) pour
ne pas réutiliser un header `X-Studio-Release` d’une ancienne publication.
Le routeur gère `If-None-Match` après la lecture du cache interne pour conserver
les réponses 304, y compris les ETag faibles. Les anciennes archives n’ont
pas été réécrites : leur configuration et leurs snapshots restent auditables.

Cette fonction ne nécessite pas de zone : elle est utilisable sur `workers.dev`.
Elle sera incluse à la prochaine publication du site. La page Cloudflare
indique si la release actuelle possède cette configuration ou si elle est prête
pour la prochaine publication. Aucun contenu WordPress en attente n’a été publié
pour les essais.

Le cache edge n’est pas simulé par les tests locaux. La commande explicite
ci-dessous déploie une copie d’un bundle public audité sur un Worker temporaire,
contrôle HIT/HEAD/304 et les routes non cachées, puis supprime ce Worker :

```bash
python3 tests/media-cache-remote.py --remote --bundle /chemin/bundle-audite
```

Les preuves sont dans `.local/media-cache-validation/remote-verification.json`.
La vérification réelle a confirmé MISS → HIT pour les trois médias JPG, WebP
et PNG, les HEAD, les 304, l’absence de cache sur HTML/recherche/erreurs et la
suppression du Worker temporaire. Le test attend la propagation de la bonne
release pour chaque méthode HTTP avant de comparer les réponses.
Le bundle a aussi passé la vérification locale complète des 13 pages,
150 assets et trois médias, ainsi que le parcours Chrome. La date de
compatibilité reste celle du runtime épinglé, validé localement.
Le routage conserve un appel au Worker principal et utilise un appel interne
pour les médias ; les appels avec Workers Cache suivent la facturation standard
des requêtes Workers. L’objectif mesuré est d’éviter les lectures R2 répétées,
sans garantir une baisse globale de facture. Voir la
[configuration Workers Cache](https://developers.cloudflare.com/workers/cache/configuration/)
et sa [facturation](https://developers.cloudflare.com/workers/cache/#pricing).

## Option de minification HTML

**Minifier le HTML**, dans la page Cloudflare de Studio, est désactivée par
défaut. Ce réglage est local au projet, indépendant des zones et de la connexion
Cloudflare. Il s’applique au prochain export, puis à la publication lorsque le
client la déclenche. Le WordPress local et le contenu du site restent intacts.

Le profil `studio-conservative-v1` utilise `html-minifier-terser` 7.2.0 et
`parse5` 7.3.0, épinglés dans le lockfile npm. Les commentaires ordinaires et
espaces superflus sont réduits ; les espaces entre mots sont conservés.
Les blocs script, style, pre, textarea et SVG sont extraits avec leurs positions
source puis réinsérés à l’identique, y compris les SVG imbriqués. Aucun CSS ou
JavaScript n’est minifié. Le marqueur de recherche `STUDIO_SEARCH_MAIN` et les
commentaires conditionnels restent disponibles.

La minification intervient sur tous les documents finaux, y compris le gabarit
de recherche et la page 404, avant les CSP, les preloads, les hashes et
l’identifiant de release. Son échec arrête l’export. Le manifeste enregistre
`export_options`, le moteur/profil et son empreinte, ainsi que `html_sizes`
avant/après. La préférence est capturée au début du build et contrôlée à la fin.
Les anciennes archives restent auditables et les rollbacks gardent leur HTML.

Validation sur la copie indépendante `starter-updates-test` : vrai export
minifié, audit CSP et hashes, 13 pages, 150 assets et parcours Chrome complet
(accordéon, pagination et recherche), WordPress arrêté pendant le test statique.
Mesure : 1 267 674 → 1 254 637 octets, soit **1,03 % avant compression HTTP**.
Cette mesure concerne cette fixture et ce profil conservateur ; elle ne prédit
pas le gain compressé d’un autre site. Preuve locale :
`.local/starter-updates-test/html-minify-verification.json`.

## Cache long des CSS, scripts, polices et icônes

Studio versionne les assets à l’export, sans modifier le starter ni Forge.
Le SHA-256 du graphe frontend détermine un répertoire commun :
`/_studio/assets/<sha256>/css/app.css`, `.../js/app.js`, `.../fonts/...`, etc.
Le graphe inclut chaque nom de fichier et son contenu. Une dépendance modifiée
produit un nouveau namespace ; un export identique conserve ses URL.

Le répertoire commun préserve les chemins relatifs entre CSS, polices, images
et chunks. Les références absolues du thème, notamment le `publicPath` du bundle
JavaScript, sont réécrites vers ce répertoire dans l’export. Le HTML, les styles
inline, les données JSON-LD et les preloads reçoivent ces références avant les
empreintes CSP, la minification et les hashes finaux.

Ces URL répondent avec `Cache-Control: public, max-age=31536000, immutable`.
Les ETag restent cohérents entre service courant et archive ; GET conditionnel
et HEAD sont pris en charge. Les anciens chemins restent des alias avec
`max-age=0, must-revalidate`, avec réponse 304 lorsque possible. Les fichiers
`robots.txt`, `sitemap.xml` et le favicon implicite `/favicon.ico` restent aussi
revalidés ; les favicons explicitement référencés dans le HTML sont versionnés.

Les fichiers courants restent servis par **Static Assets**. Avant de déployer,
Studio archive uniquement les fichiers frontend publics versionnés dans le
bucket R2 privé existant, sous `starter/_studio/assets/<sha256>/...`. L’envoi
groupé utilise `wrangler r2 bulk put`. Aucune base, aucun PHP, aucune clé ni aucun
paquet technique n’entre dans cette archive. Les erreurs restent `no-store`.

La publication compare les médias et les assets archivés à l’inventaire réel du
bucket privé, avec pagination : clé, taille, ETag MD5 et métadonnées HTTP. Les
objets identiques sont réutilisés ; seuls les objets nouveaux, manquants ou
incorrects sont envoyés, regroupés par type MIME. Les fichiers locaux restent
contrôlés par SHA-256 contre l’export audité. Un ETag multipart inconnu ne permet
pas de sauter l’envoi. Aucun objet historique n’est supprimé. Après un transfert,
un nouvel inventaire confirme les objets avant le déploiement du Worker ; une
erreur d’inventaire ou de confirmation interrompt la publication. Le cache edge
et un éventuel historique local ne remplacent jamais cette vérification R2.

Chaque tentative conserve `r2-sync-report.json` dans son dossier de release, avec
les nombres de fichiers réutilisés, envoyés, manquants et réparés, les octets et
le statut de confirmation, sans identifiant de connexion. Une reprise retrouve
les objets déjà envoyés. Le test sur la release `starter-0bd1498960105064bf34` a
réutilisé 150 objets (11 262 665 octets), sans aucun PUT. L’export et les tests
locaux restent complets : cette optimisation concerne le transfert distant R2.

Le test local charge désormais tous les médias et assets dans une seule session
Miniflare, fournie par la version verrouillée de Wrangler. Le stockage persistant
reste compatible avec `wrangler dev --persist-to`, et chaque objet conserve son
type MIME. Les tests HTTP et navigateur restent complets. Sur la release ci-dessus,
le chargement de 150 objets est passé de 4,041 s à 1,956 s lors d’une comparaison
locale (mesure ponctuelle, pas une durée totale de publication).

Les jobs conservent leurs durées par phase dans leur JSON local (`timings`).
Le dossier de release conserve aussi `publication-timings.json` : chargement R2
local, vérification HTTP locale, navigateur, synchronisation R2 distante, dry-run,
déploiement et vérification HTTP distante. Chaque étape mesure sa dernière
exécution avec une horloge monotone et indique son succès ou son échec ; les
étapes non exécutées ne constituent pas une mesure de la tentative courante.
Les durées apparaissent aussi dans le diagnostic local. Le benchmark isolé est
conservé dans `starter-cloud/local-seed-benchmark.json`.

Une préparation validée est réutilisable lorsque son empreinte d’entrée est
identique : rapport éditorial et médias WordPress, versions du runtime, URL
locale, options d’export, fichiers du thème et des extensions, scripts, Worker,
tests et dépendances verrouillées. Studio audite de nouveau le bundle conservé
et exige une preuve locale complète, navigateur compris. Une ancienne
préparation sans empreinte est reconstruite et testée une première fois. Les
entrées sont relues après préparation pour refuser une modification concurrente.

Si la release candidate correspond à la release active vérifiée, Studio confirme
l’identité distante et synchronise quand même R2 (réparation d’un objet manquant),
puis termine sans dry-run, déploiement ou nouvelle date de publication. Le message
est « Votre site est déjà à jour. Aucun redéploiement nécessaire. ». Un changement
de source invalide la préparation ; les contrôles complets sont alors relancés.

Vérification locale du 17 décembre 2026 : une préparation complète a pris 34,16 s,
puis une seconde sur les mêmes entrées 7,08 s, dont les relectures des sources et
l’actualisation du statut. Il s’agit du temps de préparation, pas du déploiement
Cloudflare. Le rapport est `starter-cloud/publication-reuse-verification.json`.

Le rendu HTML WordPress utilise un pool borné à quatre requêtes simultanées,
y compris le rendu de la page 404. L’ordre des documents reste stable et toute
réponse incorrecte interrompt l’export ; les contrôles de révision avant/après
restent actifs. Une comparaison sur les mêmes 14 routes a mesuré 1,289 s en
séquentiel et 0,486 s en parallèle, avec un HTML identique et aucune modification
de contenu (`starter-cloud/parallel-render-benchmark.json`).

Le client HTTP réutilise son contexte TLS au sein d’un processus de job, au lieu
de recharger les certificats à chaque requête de contrôle. Les certificats et
noms d’hôte HTTPS restent vérifiés ; chaque nouveau processus recharge son
contexte de confiance. Aucun contrôle HTTP n’est supprimé.

Les 17 sondes indépendantes de sécurité, recherche et méthodes HTTP sont aussi
exécutées avec huit requêtes maximum, en conservant toutes leurs assertions.
Une comparaison sur le site en ligne a mesuré 1,193 s en séquentiel contre
0,202 s en parallèle, avec les mêmes refus de Cloudflare
(`starter-cloud/behaviour-benchmark.json`).

L’interface distingue une publication en cours d’une publication interrompue :
`deployment_in_progress`, `deployed_pending_verification` et
`rollback_pending_verification` ne demandent pas de restauration pendant leur
job actif. Si le job échoue ou est interrompu sans confirmation de restauration,
l’alerte reste active. Un reçu `deployed_verified` ne déclenche jamais une demande
de restauration à cause d’un ancien statut mis en cache. L’alerte HTML est vide
avant réception du statut et une ancienne erreur n’est pas montrée pendant une
nouvelle publication.

Le nouveau Worker retrouve les namespaces absents de sa version dans cette
archive, avec chemins, extensions, type de stockage et taille bornés. Ainsi une
page déjà ouverte peut charger ses chunks après une publication ou un rollback
entre versions de ce format. Les archives ne sont pas purgées automatiquement.
Un Worker historique antérieur à ce format ne sait pas servir ces nouvelles URL :
après un rollback vers cet ancien format, recharger les onglets ouverts.

Le manifeste contient `asset_version`. L’audit recalcule le graphe depuis les
alias et compare chaque fichier versionné aux octets attendus, après adaptation
des références. La page Cloudflare distingue le cache de la release publiée
et celui prêt pour la prochaine publication. Aucun site distant n’a été modifié
pour les essais de cette étape.

Validation : 13 pages, 297 fichiers publics (147 versionnés et leurs alias),
cache long et 304 contrôlés en HTTP local, parcours Chrome avec accordéon,
pagination AJAX et recherche. Une seconde version CSS a produit un namespace
différent ; ses 147 fichiers ont été relus depuis R2 local avec le premier Worker
actif. Preuves : `.local/starter-updates-test/asset-version-verification.json`
et `.local/starter-updates-test/starter-cloud/asset-rollback-verification.json`.

```bash
python3 tests/asset-rollback-local.py --bundle /chemin/export-versionne
```

## URL internes depuis la racine

Les nouveaux exports appliquent `root-relative-v1` aux références du HTML :
scripts, feuilles de style, icônes SVG, images, srcset, preloads, formulaires,
liens de navigation, attributs de chargement différé et URL des styles inline.
Une référence interne comme `https://domaine/_studio/assets/...` devient
`/_studio/assets/...` ; les paramètres et fragments sont conservés.

La transformation utilise les positions source de `parse5`, sans resérialiser
tout le document ni toucher aux contenus textuels. Les URL externes, `data:`,
ancres locales, emails et numéros de téléphone restent intacts. Les canoniques,
liens hreflang, métadonnées sociales et données JSON-LD gardent leurs URL SEO
absolues. Le sitemap et la déclaration du sitemap dans `robots.txt` restent
également absolus : changer le domaine officiel demande toujours de régénérer
ces éléments SEO avec la bonne origine publique.

La conversion intervient avant la minification, les hashes et la CSP. Le
manifeste enregistre la politique et l’empreinte du convertisseur. L’audit refuse
les références de ressources et de navigation internes restées absolues pour
ce format. Les anciennes archives gardent leurs octets et restent vérifiables.

Le contrôle Chrome des exports de ce format utilise directement le Worker local,
sans proxy de domaine, avec WordPress arrêté. Le test vérifie que toutes les
requêtes applicatives restent sur cette autre origine, ainsi que l’accordéon,
la pagination AJAX et la recherche. Preuve locale :
`.local/starter-updates-test/relative-urls-verification.json`.

## Validation conditionnelle et propagation

Les contrôles distants attendent la release attendue pour les GET et les
requêtes conditionnelles `If-None-Match`. Les octets/hash, ETag et corps vide
du 304 restent obligatoires ; une réponse 200 n’est pas acceptée à la place.
Les réponses d’une ancienne version, les 404 de propagation et les erreurs
réseau transitoires sont réessayées jusqu’à trente fois. Une erreur persistante
déclenche toujours la restauration de la dernière publication vérifiée.

Cette attente s’applique aussi aux médias et aux assets versionnés : vérifier
seulement le premier GET pouvait déclencher à tort une restauration lorsque la
requête conditionnelle suivante arrivait sur une ancienne version.
La publication minifiée `starter-0bd1498960105064bf34` a passé les contrôles
distants des 13 pages, 297 assets et trois médias. Quatre rechargements de
l’accueil, dont `no-cache`, ont donné les mêmes octets et le même identifiant.
Preuve : `.local/html-publication-debug/reload-verification.json`.


### Vérification des objets immuables servis depuis le cache

Une image `/media/<sha256>.<extension>` ou un asset `/_studio/assets/<graphe>/...`
peut être réutilisé depuis un cache créé par une publication antérieure. Son
header `X-Studio-Release` peut donc être ancien sans que son contenu soit obsolète.
La vérification de ces objets exige le SHA-256 exact de leurs octets, le cache
immuable, l’absence de cookie, le MIME prévu pour les médias et un 304 vide avec
le même ETag lors de la requête conditionnelle. Elle ne demande pas que le header
de release de ces seuls objets corresponde à la publication courante.

Les pages HTML et les alias non versionnés exigent toujours la release courante
et leur empreinte exacte : un ancien Worker ne peut pas valider une publication.
Une empreinte différente, un ETag incorrect ou un faux 304 échouent toujours.
Ce contrôle évite un rollback injustifié lorsque Cloudflare réutilise une image
inchangée portant encore le header de sa publication initiale.
