# WP Static Studio

> **Chantier en pause — direction du 18 décembre 2026 :**
> [Starter, Forge, moteur d’export commun et destinations de publication](docs/STARTER-FORGE-STUDIO.md).
> Ce document conserve les décisions et les étapes de reprise ; il précise les
> évolutions proposées par rapport à l’architecture historique décrite ci-dessous.

Depuis la racine du projet, lancer l’application macOS :

```bash
npm run studio:desktop
```

> Application desktop de gestion, administration et publication de sites WordPress existants pour les clients d'une agence. Architecture Cloudflare-first.

Direction de livraison retenue : [source Git et sauvegarde privée, avec `.wpstudio`
comme variante portable](docs/GIT-AND-PACKAGES.md). Le contrat d’installation doit
être commun aux deux parcours. Cette évolution et le travail compagnon dans le
starter sont proposés ; l’installation depuis Git n’est pas encore implémentée.

État au 16 décembre 2026 : [fixture WordPress locale isolée et ses tests](prototype/README.md),
avec [export statique audité et testé sans backend](prototype/STATIC.md).
Un [prototype Cloudflare avec Static Assets et API D1](cloud/README.md) est publié
sur [workers.dev](https://wpstudio-demo-4c8ef29e.natjo.workers.dev/).
Le [cycle distant avec médias R2, D1 et rollback est validé](cloud/MEDIA-RELEASES.md),
y compris avec WordPress et MariaDB locaux arrêtés.
Le [transport signé du starter Lonsdale par paquet `.wpstudio`](prototype/starter/README.md)
est implémenté et testé sur deux WordPress locaux isolés.
Le [paquet de livraison v2](docs/DELIVERY-PACKAGES.md) inclut désormais une
description portable signée et crée sa configuration locale à l’import, sans
secret Cloudflare ni droit de publication implicite.
Le parcours **[Ajouter un site](docs/ADDING-SITE.md)** vérifie le paquet, propose
une confirmation puis installe et sélectionne sa copie locale. Un projet déjà
présent est ouvert sans remplacer ses contenus.
Le [format de site client natif](docs/CLIENT-SITE-PACKAGES.md) prend en charge
un cœur et un thème distincts du starter, avec capture source en lecture seule
et import en mode géré.
Le [starter dispose de son propre export Cloudflare](cloud/STARTER.md), publié
sur [son site de test](https://wpstudio-starter-4c8ef29e.natjo.workers.dev/),
avec recherche publique, pagination HTML et médias R2.
Son cycle publication A → B → rollback A est validé, avec médias conservés
et contenu local restauré.
Une [première interface desktop Tauri](docs/INTERFACE.md) pilote le projet local,
la publication et l’historique avec restauration. WordPress est intégré dans
une vue dédiée ; la prévisualisation reste dans le navigateur.
La [configuration par site](docs/SITE-CONFIGURATION.md) sépare désormais l’identité
et la destination Cloudflare. Le [sélecteur multisite](docs/MULTISITE.md) retrouve
les projets enregistrés, avec tâches et profils WordPress distincts.
Les réglages Cloudflare restent côté configuration agence ; leur page est retirée
de Studio. L’option **Minifier le HTML**, directement dans la sidebar et désactivée
par défaut, s’applique aux
prochains exports et conserve les blocs sensibles ainsi que les contrôles CSP.
Les CSS, scripts, polices et icônes sont versionnés par Studio lors de l’export,
avec un cache navigateur d’un an et une archive publique contrôlée dans R2 privé.
Le transfert R2 est incrémental : les médias et assets identiques sont réutilisés ;
seuls les objets nouveaux, manquants ou incorrects sont envoyés et vérifiés.
Les ressources et liens internes sont exportés avec des chemins depuis la racine ;
les URL absolues nécessaires au SEO sont conservées.
Les nouveaux exports activent le cache edge des médias R2 sur `workers.dev` ;
le passage MISS → HIT, les requêtes HEAD et les réponses 304 ont été vérifiés
sur un Worker temporaire supprimé après les essais.
Le [moteur de mises à jour techniques signées](docs/TECHNICAL-UPDATES.md) est
disponible depuis **Installer une évolution du site** dans la sidebar, avec
sélection du paquet, sauvegarde, contrôle sur une copie isolée et retour à
l’ancien code conservant les saisies récentes.
Un [moteur WordPress natif macOS](docs/NATIVE-RUNTIME.md) embarque PHP 8.3 et MariaDB 11.4
pour les copies locales sans Docker, avec import et migration sauvegardée.
La distribution client autonome, la synchronisation partagée, les mises à jour différentielles
et la distribution distante des paquets restent à développer.
L'intégration dans Forge est différée jusqu'à ce que Forge soit prêt.
Le [parcours de livraison agence → client](docs/AGENCY-CLIENT-DELIVERY.md) est défini :
préparation agence indépendante de Forge, configuration automatique dans Studio et
publication déléguée à un service privé. Ce mode client reste à implémenter ;
l’application actuelle utilise encore la connexion Wrangler du développeur.

## 1. Vision et périmètre

Permettre à un client non technique de gérer son site dans WordPress local, prévisualiser ses modifications, collaborer avec d'autres administrateurs et publier sur Cloudflare. Le site public combine HTML pré-généré et véritables endpoints REST. Aucun serveur PHP ou MariaDB exposé en production.

WP Forge reste une application indépendante réservée à la création et au développement des sites : starter kit, CPT, taxonomies, ACF, templates. WP Static Studio importe un site existant et ne crée pas de site vierge. Le workflow Git existant de Forge est conservé intégralement. Cloudflare est un module optionnel par projet, indépendant de Git. Studio ne dépend pas de Git pour son fonctionnement.

## 2. Architecture cible

```mermaid
flowchart TD
  A[Agence / WP Forge / IDE] --> R[R2 privé : packages techniques]
  R --> L[WP Static Studio : WordPress local]
  L <--> W[Worker privé : API Studio]
  M[Autres administrateurs locaux] <--> W
  W <--> D[D1 Studio : contenus et révisions]
  W <--> R
  L --> B[Build HTML + export public]
  B --> Q[Validation et publication]
  Q --> P[Workers Static Assets]
  Q --> E[D1 Production]
  Q --> O[R2 médias publics]
  V[Visiteurs] --> P
  V --> API[Worker API publique]
  API --> E
  V --> O
```

### Stack

| Couche | Technologie |
|---|---|
| Desktop | Tauri 2, Rust, HTML/CSS/JS ou TypeScript |
| CMS local | WordPress, PHP, MariaDB, WP-CLI |
| Bridge | Plugin wp-static-bridge |
| API distante | Cloudflare Workers, TypeScript |
| Données | Cloudflare D1 (SQL SQLite) |
| Fichiers | Cloudflare R2 |
| Hébergement | Workers Static Assets |
| Réseau | CDN Cloudflare, HTTPS, HTTP/3 si négocié, compression |
| Secrets locaux | Trousseau système, Keychain sur macOS |

Priorité macOS ; portage Windows à étudier. Versions et distribution des binaires à valider. Docker Compose reste le runtime historique et celui de Forge. Studio propose un [moteur natif macOS](docs/NATIVE-RUNTIME.md) PHP/MariaDB pour les nouvelles copies et une migration des copies Docker existantes. La distribution client complète, les licences et les autres plateformes restent à finaliser. D1 ne remplace pas directement MariaDB dans WordPress. Aucun SQLite WASM, Service Worker d'émulation REST ou synchronisation Git dans le périmètre principal.

## 3. Expérience client

Interface française simple : Dashboard, Administration WordPress, Preview, Synchronisation, Publication, Historique, Réglages. Bouton principal « Publier mon site ». Les fonctions techniques restent réservées à l'agence.

Parcours : invitation individuelle, authentification, récupération du package du site, installation locale, édition dans wp-admin, prévisualisation, synchronisation, publication. Distinguer clairement modifications locales, synchronisées et publiées. Afficher progression, erreurs compréhensibles et possibilité de réessayer. Ne jamais afficher un succès avant confirmation distante.

Chaque projet dispose d'un environnement local isolé, de ports loopback, de sa base et de ses médias. Sauvegarder avant import ou migration. Le travail éditorial hors ligne est possible ; synchronisation et publication nécessitent Internet.

## 4. Compatibilité WordPress et starter kit

Conserver les templates PHP, WP_Query, ACF, CPT, taxonomies, menus, CSS/JS et composants existants pendant le build. WordPress reste le moteur de rendu. Aucun remplacement systématique des templates par un framework JS.

Inventorier les routes, archives, pagination, langues, sitemap, robots, redirections, liens canoniques, images responsives et dépendances. Les fonctions PHP exécutées à chaque visite, sessions, AJAX admin-ajax, formulaires, recherche serveur et plugins dynamiques doivent être audités et adaptés. Une compatibilité universelle n'est pas promise.

Le plugin `wp-static-bridge` fournit : inventaire des routes et endpoints, export des entités et champs autorisés, UUID stables, journal de modifications, import idempotent, rendu de composants PHP, diagnostics et configuration de publication. Les permissions WordPress et nonces restent nécessaires pour ses routes locales. Aucun secret Cloudflare dans le plugin public.

## 5. Données et synchronisation

### Trois espaces de données

- MariaDB locale : copie de travail WordPress, administration et preview.
- D1 Studio privée : source de référence éditoriale partagée, brouillons, révisions, projets et permissions.
- D1 Production : projection des seules données publiables, accessible exclusivement via des endpoints autorisés.

Séparer les bases privées et publiques ; privilégier l'isolation par projet. Le nombre de bases et les quotas peuvent imposer un plan payant ou une autre stratégie d'isolation. Ne pas mutualiser sans contrôle d'accès systématique et tests inter-clients.

### Modèle canonique

Entités : contenus, champs ACF, taxonomies, relations, menus, médias et options explicitement autorisées. UUID stable indépendant des IDs WordPress locaux ; version de schéma, révision, statut, auteur, date de modification et marqueur de suppression. Les médias sont identifiés par hash et référencés par UUID.

Exemple de tables conceptuelles : projects, memberships, entities, entity_revisions, change_log, media, releases. En production : public_posts, public_terms, public_relations, public_fields, rendered_components. Indexer selon les requêtes réelles ; pas de copie brute de wp_options ou wp_users.

### Protocole

1. Exporter les modifications locales et leur révision de base.
2. Récupérer les changements distants depuis un curseur stable.
3. Envoyer les modifications avec clé d'idempotence et révision attendue.
4. Le serveur valide identité, projet, droits, schéma et révision ; refuser une écriture concurrente (409).
5. Résoudre explicitement les conflits ; ne jamais écraser silencieusement.
6. Importer les changements en plusieurs passes : entités, correspondances UUID/ID, relations et médias.
7. Conserver un journal et un état de synchronisation récupérable après interruption.

Utiliser des opérations atomiques D1 adaptées et tester les reprises. Les suppressions sont propagées via tombstones. Aucun merge de dumps SQL. Pas de collaboration temps réel dans le MVP. Bloquer la publication en cas de conflits non résolus.

## 6. API Cloudflare Workers

Séparer le Worker privé de gestion du Worker public. Les bindings D1/R2 privés ne doivent pas être accessibles au Worker public. Le navigateur ne reçoit jamais d'identifiant Cloudflare ou de connexion SQL.

### API Studio (proposition)

```text
GET  /api/projects
GET  /api/projects/:id/changes?cursor=...
POST /api/projects/:id/sync
GET  /api/projects/:id/releases
POST /api/projects/:id/publish
POST /api/projects/:id/rollback
GET  /api/projects/:id/usage
```

Authentification individuelle via fournisseur OIDC/PKCE ou solution équivalente à valider. Autorisation serveur par projet et opération. Rôles : agence, éditeur, responsable de publication. Sessions révocables, tokens courts, limitation de débit et journal d'audit. Les tokens de déploiement restent dans un service de confiance ; jamais distribués aux clients.

### API publique compatible WordPress

Conserver autant que possible les URLs utilisées par le starter kit :

```js
fetch('/wp-json/wp/v2/news?per_page=12&page=1');
```

En local, WordPress répond. En production, un Worker interroge D1. Définir un contrat par endpoint : format JSON, champs ACF publics, filtres, tri, pagination, X-WP-Total et X-WP-TotalPages, erreurs et codes HTTP. Les endpoints PHP personnalisés doivent être réimplémentés explicitement.

Exemple simplifié, non implémenté :

```ts
const { results } = await env.PUBLIC_DB.prepare(
  'SELECT id, slug, title FROM public_posts WHERE post_type = ? AND release_id = ? ORDER BY published_at DESC, id DESC LIMIT ? OFFSET ?'
).bind('news', releaseId, limit, offset).all();
return Response.json(results);
```

Valider et borner les paramètres ; requêtes préparées ; listes autorisées pour colonnes et tris. Pas de SQL arbitraire fourni par le navigateur. Les routes inconnues renvoient une erreur explicite. Tester les réponses contre WordPress. Les formulaires et écritures publiques nécessitent des endpoints séparés, validation, anti-abus et stockage privé approprié.

## 7. Build statique

Le moteur local utilise WordPress pour générer le HTML depuis une révision précise des contenus et du package technique. Inventorier les URLs, rendre les pages, copier les ressources, réécrire les liens locaux, générer sitemap/robots et page 404. Vérifier les redirections, URLs absolues, permaliens, pagination, assets CSS et références srcset.

Exporter vers D1 Production uniquement les champs publics autorisés et les composants PHP pré-rendus nécessaires aux listes dynamiques. Prévoir une projection par release. Ne pas exporter de brouillons, contenus privés, utilisateurs, mots de passe, tokens, options brutes ou métadonnées internes. Les composants HTML exportés doivent être assainis selon leur contexte.

Produire un manifeste : release_id, révision éditoriale, version technique, version de schéma, routes, hashes SHA-256, tailles, médias, endpoints, résultats d'audit. Le build doit être reproductible autant que possible. Aucun PHP, dump SQL, .env, wp-config.php ou archive privée dans les artefacts publics.

## 8. Publication Cloudflare

Workers Static Assets sert HTML/CSS/JS ; R2 sert les médias volumineux via domaine personnalisé et CDN selon configuration. L'API dynamique est routée vers Workers, idéalement sous le même domaine pour éviter CORS inutile.

Pipeline : synchroniser, figer une révision, construire, auditer, transférer les fichiers manquants, préparer les données D1 et médias de la release, tester la version candidate, activer la release, vérifier la production et enregistrer le résultat. Utiliser les API officielles de déploiement et leurs mécanismes de transfert différentiel lorsque disponibles.

La cohérence entre assets, Worker et D1 est essentielle : pas de remplacement destructif de la base active avant activation. Associer chaque version Worker/HTML à un release_id immuable, conserver les données et médias des versions restaurables. Sérialiser les publications par projet, vérifier la révision attendue et prévoir reprise/compensation après échec. Il n'existe pas de transaction distribuée automatique entre D1, R2 et Workers.

Le build local est le choix MVP ; pour une agence multi-clients, évaluer un runner de confiance pour reconstruire et valider les artefacts sans exécuter de code client avec des secrets. Cloudflare Workers n'exécute pas nativement un build WordPress PHP/MariaDB classique. Un runner externe peut donc être nécessaire.

Rollback : réactiver une version compatible du Worker, des assets et de la projection D1 ; vérifier la santé du site. Ne jamais écraser les brouillons ou les contenus éditoriaux récents. Définir une rétention configurable des releases et sauvegardes.

## 9. Assets, cache et performance

### Politique initiale (configurable par l'agence)

| Ressource | Navigateur | CDN |
|---|---|---|
| CSS/JS/fonts/images avec hash | 1 an, immutable | Longue durée |
| HTML | Revalidation | Court ou revalidation |
| API publique GET | Court, selon endpoint | Cache explicite par release |
| API privée et administration | no-store | Bypass |
| Réponses personnalisées | no-store par défaut | Bypass |

```http
Cache-Control: public, max-age=31536000, immutable
```

Appliquer uniquement aux URLs immuables. Hash du contenu et réécriture des références HTML, CSS, JS, manifests et srcset. Attention aux imports dynamiques et aux fichiers référencés par des scripts tiers. Conserver les anciens assets tant qu'une release les référence. Purge sélective lorsque nécessaire ; le cache navigateur immutable ne peut pas être purgé à distance.

Utiliser `_headers` pour les assets statiques lorsque compatible ; les réponses Workers définissent leurs propres en-têtes. Vérifier les règles de cache effectives et ne pas supposer que toutes les réponses dynamiques sont mises en cache automatiquement. Clé de cache incluant release et paramètres normalisés ; ne jamais mettre en cache une réponse privée ou personnalisée.

Optimisations locales : minification CSS/JS, conversion WebP/AVIF, images responsives, WOFF2 et sous-ensembles de fonts si licences compatibles. Préserver les originaux. HTTP/3, TLS 1.3, Brotli/Gzip selon négociation et configuration Cloudflare. Mesurer les performances plutôt que garantir un gain.

### Politique cookies

Cookies autorisés sur les pages et API selon les besoins du projet ; ressources statiques sans cookies applicatifs par défaut. Prévoir un sous-domaine assets dédié lorsque le site utilise des cookies de session. Le même domaine reste possible si les cookies sont absents ou limités à des chemins qui excluent les assets. Les cookies ne peuvent pas être interdits par extension de fichier seule. Configurer CORS pour les fonts et ressources qui le nécessitent ; tester le coût de la connexion supplémentaire. Cookies nécessaires à une session limités à l'hôte concerné, Secure, HttpOnly et SameSite adaptés. Ne pas définir de cookie global Domain=.monsite.fr pour les sessions privées. Ne pas émettre Set-Cookie sur les assets. Supprimer les cookies transmis en amont uniquement si cela ne modifie pas une fonctionnalité nécessaire ; cela n'empêche pas leur envoi initial par le navigateur. Vérifier cookies Cloudflare de sécurité, scripts tiers et consentement selon les fonctionnalités. Ne pas promettre zéro cookie absolu.

### Audit

Mesurer Cache-Control, Age, CF-Cache-Status lorsque pertinent, protocole h3, compression, poids des assets, cookies, requêtes, LCP/INP/CLS, SEO, accessibilité et écoconception. Distinguer mesures laboratoire et terrain. Tester à froid et à chaud, mobile et réseau dégradé.

## 10. Sécurité et exploitation

- Services locaux liés à loopback ; isoler les projets, protéger les routes locales et vérifier les origines IPC Tauri. Pas de privilèges shell génériques depuis le frontend.
- Packages techniques signés ou vérifiés par hash authentifié ; migrations versionnées ; dépendances verrouillées. Les sources nécessaires à WordPress local restent lisibles sur la machine du client.
- Contrôler les droits côté serveur ; ne jamais faire confiance au project_id fourni sans vérification de membership.
- Secrets dans Keychain et secrets Workers ; tokens à privilèges minimaux, rotation et révocation. Aucun token agence dans le build ou le desktop.
- CSP adaptée, X-Content-Type-Options, Referrer-Policy, protection framing, HTTPS et HSTS après validation du domaine. Assainir HTML, contrôler uploads et MIME, prévenir XSS et injections.
- Audit bloquant des artefacts : secrets, fichiers interdits, contenus privés, liens locaux, erreurs HTTP et endpoints non autorisés. Tests d'isolation inter-clients et cache privé/public.
- Sauvegardes privées R2, rétention, contrôle d'accès et tests de restauration. Les sauvegardes peuvent contenir des données personnelles : minimisation, suppression et politique RGPD à définir. Aucun backup public.
- Journaux structurés sans secrets ni données personnelles inutiles ; suivi des erreurs, quotas, publications et opérations sensibles.

## 11. Livraison et mises à jour agence

R2 privé conserve les packages techniques immuables : thème, plugins autorisés, ACF JSON, versions verrouillées, migrations et configuration. L'agence publie une nouvelle version ; Studio vérifie intégrité et compatibilité, sauvegarde, applique les migrations et teste avant activation. Ne jamais remplacer la base éditoriale du client par celle de l'agence. Restaurer la version locale précédente en cas d'échec. Le protocole est indépendant de WP Forge.

## 12. Coûts et quotas

Objectif : démarrer sur les offres gratuites Cloudflare, hors domaine et éventuels services externes. Les limites Workers, D1, R2, Static Assets, taille des fichiers et nombre de bases sont à vérifier dans la documentation officielle au moment du prototype. Les quotas sont souvent mutualisés au niveau du compte ; les lectures D1 comptent les lignes parcourues, pas seulement celles retournées. R2 peut nécessiter l'activation de la facturation même dans son quota gratuit. Aucun coût nul garanti.

Module Usage : consommation par projet, estimations, alertes avant seuils, état des quotas, coûts éventuels. Ne pas promettre de plafond financier automatique si le fournisseur ne le garantit pas. Prévoir dégradation contrôlée des endpoints en cas de quota atteint ; les pages statiques doivent rester servies indépendamment lorsque possible.

Documentation de référence (à vérifier avant implémentation) :
- https://developers.cloudflare.com/workers/static-assets/
- https://developers.cloudflare.com/workers/platform/pricing/
- https://developers.cloudflare.com/d1/platform/pricing/
- https://developers.cloudflare.com/d1/platform/limits/
- https://developers.cloudflare.com/r2/pricing/
- https://developers.cloudflare.com/cache/
- https://developers.cloudflare.com/api/

## 13. Structure proposée du projet

```text
wp-static-studio/
  README.md
  src/                    # Interface desktop
  src-tauri/              # Rust, orchestration, IPC
  wordpress/
    wp-static-bridge/     # Plugin compagnon
  cloud/
    studio-worker/        # API privée
    public-worker/        # API publique et assets
    migrations/           # Schémas D1 versionnés
  packages/
    contracts/            # Contrats API et schémas
    build/                # Génération et optimisation
  tests/
    fixtures/
    integration/
    security/
  docs/
```

Structure indicative, à adapter après inspection du starter kit. Ne pas intégrer le code de WP Forge. Ne pas committer de secrets, données clients, binaires privés ou fichiers générés sensibles.

## 14. Roadmap et critères d'acceptation

### Phase 0 — Proof of concept Cloudflare (prioritaire)

Créer un environnement de test distinct de la production. Valider aussi un aller-retour export/import Docker local avec le contrat de package décrit ci-dessous, sans modifier le workflow Git existant. Utiliser un petit WordPress de démonstration avec un CPT news, taxonomie, champ ACF et composant PHP. Générer quelques pages HTML, publier sur Workers Static Assets, exporter les données publiques vers D1, reproduire un endpoint REST paginé et servir un média R2. Vérifier les quotas actuels et la méthode de déploiement. Mesurer latence API froide/chaude, cache, taille transférée, HTTP/3 si disponible et comportement mobile. Tester une nouvelle release puis un rollback cohérent. Vérifier absence de données privées et cookies applicatifs sur assets. Documenter les résultats et les limites ; ne pas inventer de benchmark.

Acceptation : pages accessibles sans PHP distant, endpoint compatible avec la fixture WordPress, pagination correcte, média accessible, cache vérifié, aucune fuite de données privées, retour à la release précédente testé. Utiliser des données fictives et des identifiants de test ; demander configuration et autorisation avant déploiement réel.

### Phase 1 — Desktop et import

La livraison client est conditionnée au [parcours agence → client](docs/AGENCY-CLIENT-DELIVERY.md),
notamment à l’authentification et aux droits serveur ; elle ne doit pas attendre
la phase de collaboration pour intégrer ces contrôles.

Importer un package .wpstudio produit depuis Docker Forge, démarrer/arrêter WordPress local, wp-admin et preview, sauvegarde/restauration, isolation des projets. Tester le starter kit réel lorsqu'il est fourni.

### Phase 2 — Build statique

Inventaire des routes, rendu PHP, assets, sitemap, liens, manifestes, preview statique et audit bloquant. Tester CPT, taxonomies, ACF et pagination.

### Phase 3 — D1 et API

Schémas, projections publiques, endpoints WordPress prioritaires, contrats et tests de parité. Pas d'émulation SQL dans le navigateur.

### Phase 4 — Assets et performance

Hash, cache, compression, images, fonts, cookies, headers et rapport de mesures.

### Phase 5 — Publication

Déploiement Cloudflare, release immuable, vérifications, historique, reprise et rollback. Tester les échecs partiels.

### Phase 6 — Collaboration

Authentification, invitations, rôles, synchronisation par UUID et révision, conflits, médias et migrations. Tester deux administrateurs concurrents et l'isolation de deux projets.

### Phase 7 — Sécurité et audits

Tests d'autorisation, XSS, secrets, cache, sauvegardes, quotas et conformité. Les contrôles de sécurité essentiels sont présents dès la phase 0, pas reportés à cette phase.

### Phase 8 — Distribution

Packaging macOS, signature/notarisation, mises à jour, onboarding client, documentation et support. Windows ultérieurement selon besoins.

## 15. Instructions pour Codex

Lire intégralement ce README avant de coder. Commencer uniquement par la phase 0. Inspecter le dépôt existant et préserver le travail déjà réalisé. Proposer un plan court, identifier les hypothèses, créer une fixture reproductible et des tests. Ne pas créer toute l'application ni ajouter des dépendances inutiles. Ne pas réintroduire GitHub Pages ou SQLite WASM comme architecture principale. Ne pas supposer l'accès à un compte Cloudflare ; documenter les variables nécessaires sans valeurs secrètes. Ne pas déployer sur un compte réel sans autorisation. Signaler les incompatibilités WordPress/ACF au lieu de les masquer. Mettre à jour la documentation avec les résultats réellement observés.

## 16. Décisions restant à valider

- Fournisseur d'identité, modèle de compte Cloudflare agence/client et isolation des bases selon quotas.
- Stratégie exacte de publication cohérente D1/Worker/assets et runner de confiance éventuel.
- Compatibilité réelle du starter kit, endpoints personnalisés et plugins WordPress.
- Distribution des binaires locaux, licences et mises à jour.
- Coûts réels, performances, politique de sauvegarde et rétention.

Ce README décrit une architecture cible, pas une application déjà implémentée ni une infrastructure testée.


## 17. Intégration WP Forge — module Cloudflare optionnel

### Principes non négociables

- Conserver les fonctionnalités Docker, starter kit, création de pages, CPT, taxonomies et Git existantes. Ne pas refondre Forge pour intégrer Studio.
- Git et Cloudflare sont deux options indépendantes par projet : Git seul (workflow classique), Cloudflare seul (livraison Studio), ou hybride (recommandé en agence). Aucun compte Cloudflare requis pour les projets classiques.
- Git reste la source de référence du code ; R2 conserve les artefacts techniques immuables ; D1 Studio est la référence éditoriale ; les déploiements Cloudflare représentent les versions publiées.
- Les clients n'ont pas besoin de compte Git ni de token Cloudflare agence. Forge et Studio restent des applications distinctes.

### Module Forge proposé

Menu Cloudflare activable par projet : Overview, Environments, Synchronisation, Packages, Releases, Assets & Cache, Clients, Backups, Usage, Settings. Les opérations sensibles sont soumises aux permissions distantes. Inspecter le code Forge avant de choisir les chemins et le langage d'intégration.

| Action | Forge | Studio |
|---|---|---|
| Git pull / commit / push | Workflow existant | Non requis |
| Export Docker et livraison technique | Oui | Import et installation |
| Pull des contenus et médias | Oui, pour développement | Oui, pour édition |
| Publication préproduction | Agence autorisée | Selon rôle |
| Publication production | Agence autorisée | Client autorisé |
| Configuration des règles | Agence | Application selon droits |

## 18. Contrat WP Studio Package Format (proposition v1)

Archive ZIP portant l'extension `.wpstudio`, indépendante du langage et du runtime des deux applications.

```text
site-1.0.0.wpstudio
  manifest.json
  docker-compose.yml
  database/wordpress.sql
  wordpress/wp-content/themes/
  wordpress/wp-content/plugins/
  wordpress/wp-content/mu-plugins/
  wordpress/wp-content/uploads/
  config/php.ini
  config/wordpress.json
  studio/export-rules.json
  studio/api-routes.json
  studio/cache-rules.json
  studio/cloudflare.json
  migrations/
```

Manifeste : format_version, package_type (full, update, config), project_id, package_id, technical_version, git_commit facultatif, versions WordPress/PHP/MariaDB, images Docker épinglées, compatibilité minimale, révision éditoriale de base, liste des fichiers et SHA-256, signature authentifiée. Aucune clé secrète dans les configurations.

- Full : installation initiale, dump SQL nettoyé, code et médias nécessaires.
- Update : code, dépendances, ACF JSON, migrations ; aucun dump écrasant les contenus clients.
- Config : règles d'export, API, cache, cookies et publication ; pas de secrets.

Exporter depuis les volumes Docker et MariaDB via WP-CLI ou outil de dump compatible. Identifier les vrais services Compose et chemins du projet ; vérifier la disponibilité de WP-CLI. Figer les écritures ou utiliser une sauvegarde cohérente des fichiers et de la base. Ne pas exporter les images Docker complètes si des images reproductibles suffisent. Nettoyer secrets, sessions, comptes et données non nécessaires dans une copie isolée ; ne jamais modifier la base source pour nettoyer le package. Préserver les données éditoriales autorisées et vérifier les licences des plugins.

Import : authentifier le manifeste, vérifier hash/signature, taille et chemins (zip slip, symlinks, archive bomb), contrôler Compose et migrations avant exécution, restaurer dans un environnement isolé, générer de nouveaux secrets, adapter les URL avec WP-CLI search-replace compatible avec les données sérialisées, remapper les IDs et tester wp-admin et preview. Sauvegarder avant remplacement et restaurer en cas d'échec. Ne pas exécuter automatiquement un package non fiable.

Stockage R2 privé : téléchargement via API autorisée ou URL signée de courte durée ; accès contrôlé par projet, versions immuables et rétention. Les sources installées localement restent accessibles au client. Un package complet n'est pas une sauvegarde publique.

## 19. Environnements et synchronisation des évolutions

| Environnement | Composition |
|---|---|
| Local Forge | WordPress Docker, branche Git, copie de travail des contenus |
| Local Studio | WordPress Docker, copie éditoriale, preview |
| Préproduction | Worker, assets, D1 et médias isolés ; accès protégé et noindex |
| Production | Worker, assets et projection D1 publiés |
| Éditorial privé | D1 Studio, médias privés et packages R2 |

Il n'existe pas de WordPress PHP distant en préproduction ou production. Pull signifie reconstruire une copie locale depuis un package technique, les snapshots privés autorisés et les données éditoriales, jamais depuis le seul HTML ou D1 Production.

Deux sources de pull distinctes : état publié exact d'une release (préprod ou prod) et état éditorial courant (incluant les brouillons autorisés). Afficher clairement la différence. Les snapshots de release doivent permettre la reconstruction des données nécessaires ; la projection publique seule est insuffisante. Préprod utilise des données minimisées ou anonymisées lorsque nécessaire. Ne jamais copier les secrets, sessions ou données privées inutiles.

Workflow d'évolution : Git pull ; choisir la release ou la révision éditoriale à récupérer ; sauvegarder le local et afficher le diff ; restaurer dans un environnement de développement distinct ; développer et tester ; commit/push Git selon le workflow existant ; créer un package technique ; livrer sur R2 ; appliquer les migrations sur une copie de préprod ; construire et valider ; récupérer les dernières révisions éditoriales ; appliquer les migrations compatibles et reconstruire la release de production ; activer après contrôles et autorisation. Ne pas promouvoir aveuglément une ancienne base de préprod. Le client peut continuer à éditer pendant le développement ; prévoir une courte fenêtre de verrouillage si une migration incompatible l'exige.

Synchronisation sélective : thème, plugins, ACF JSON et définitions CPT depuis la version technique ; contenus, termes, relations et médias depuis la source éditoriale autorisée. Ne pas écraser les modifications locales non commitées ni les contenus récents. Conflits explicites et sauvegardes avant import. Les modifications de structure nécessitent migrations versionnées, testées, idempotentes lorsque possible et stratégie de restauration.

Versionnement indépendant : technical_version (ex. 1.4.0), content_revision (ex. r248), release_id (ex. v32). Chaque release référence le package, le commit Git si disponible, le schéma et la révision éditoriale. Rollback de publication sans retour arrière des brouillons ; migration destructive uniquement avec sauvegarde et procédure de récupération vérifiée.

## 20. Développement coordonné des deux applications

Contrat commun `wp-studio-core` : schémas JSON, fixtures, validation, packaging, versionnement, migrations, tests de compatibilité et protocole de synchronisation. Une bibliothèque partagée est optionnelle selon les stacks ; le contrat reste indépendant. Ne pas imposer Rust à Forge sans inspection.

Ordre recommandé :
1. Forge : export local full et tests de non-régression Docker/Git.
2. Studio : import local du même package et comparaison des contenus, ACF, médias et rendu.
3. Cloudflare : preuve de concept Workers/D1/R2/Static Assets, livraison privée et permissions.
4. Forge : option Cloudflare par projet, environnements, pull sélectif et packages update/config.
5. Studio : installation et mises à jour techniques, publication, synchronisation et conflits.
6. Test de bout en bout : client modifie un contenu pendant une évolution Forge ; déployer préprod puis prod sans perdre ce contenu ; tester rollback et isolation des clients.

Ces étapes complètent la roadmap Studio, sans autoriser une implémentation intégrale immédiate. Pour Codex dans Forge : inspecter le dépôt, préserver Git et Docker, commencer par l'export local et le contrat de package. Pour Codex dans Studio : commencer par le prototype et l'import local. Aucun déploiement réel ni mutation de dépôt distant sans autorisation. Les choix de runtime client, authentification, quotas, compatibilité des plugins et mécanisme de release restent à valider expérimentalement.
