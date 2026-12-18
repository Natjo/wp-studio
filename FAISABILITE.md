# Faisabilité de WP Static Studio à partir de WP Forge

Analyse du 15 décembre 2026. Lecture du README Studio, du code de
`../lonsdale-forge` et de certains fichiers du starter local
`../starterkit-lonsdale-2027`. Aucun lancement Docker, test d'import, build,
benchmark ou déploiement n'a été effectué. La copie locale du starter ne prouve
pas la compatibilité des versions utilisées par tous les sites clients.

## Verdict

L'architecture est réalisable pour des sites WordPress dont les fonctionnalités
publiques sont inventoriées et adaptées. Forge fournit une expérience utile de
Tauri, WordPress local, ACF et Docker. Il ne fournit pas encore le système de
publication, les packages installables ou la collaboration décrits par Studio.

Studio contient actuellement uniquement son README avant cette note. Le projet
reste donc à construire. Garder deux applications indépendantes et un contrat de
package commun est cohérent avec les contraintes observées. Aucun besoin de
refondre Forge ou de changer son workflow Git pour prouver le concept.

## État constaté dans Forge

| Besoin Studio | Existant observé | Écart |
|---|---|---|
| Desktop | Tauri 2, Vue 3, TypeScript, Vite et Rust | Stack adaptée ; Studio reste une application distincte |
| WordPress local | Installation, contrôles et commandes Docker/WP-CLI | Runtime Studio autonome à définir |
| Base locale | MariaDB externe aux services du starter, généralement sur le poste hôte | Fournir une base propre à chaque projet Studio |
| Export | ZIP SQL et/ou uploads | Aucun package technique complet et authentifié |
| Édition ACF | Lecture des contributions WordPress et réconciliation avec l'éditeur Forge | Ne constitue pas un protocole de synchronisation multi-postes |
| Secrets | Intégration Keychain macOS pour des identifiants WordPress | Authentification distante et sessions Studio à créer |
| Git | Modules dédiés au workflow de développement | Préserver ce fonctionnement ; Studio n'en dépend pas |
| Statique et Cloudflare | Aucun module de publication Cloudflare repéré dans le code inspecté | Génération, API, stockage, déploiement et releases à développer |

Sources principales : `../lonsdale-forge/package.json`,
`src-tauri/Cargo.toml`, `src-tauri/src/runtime.rs`,
`src-tauri/src/runtime/docker.rs`, `src-tauri/src/runtime/site_export.rs`,
`src-tauri/src/runtime/manage/sync.rs`, `src/wordpress/contribution-sync.ts`,
`src-tauri/src/runtime/auth/wordpress_credentials.rs` dans Forge.

## Écarts à traiter en premier

### 1. L'export actuel n'est pas un package Studio

L'export Forge contient `database.sql` et/ou `uploads/`. Il exclut thème,
plugins et configuration. Il vérifie le thème actif, refuse le multisite et
exporte toutes les tables correspondant au préfixe, y compris celles des plugins.
Le SQL n'est pas nettoyé pour une livraison client : le README Forge indique
explicitement qu'il peut contenir des données personnelles et des clés de plugins.

La transaction SQL ne crée pas un instantané commun avec les médias. Les liens
physiques utilisés pour préparer les médias ne figent pas leur contenu face à
une écriture concurrente. Le verrou Forge ne bloque pas les écritures wp-admin.

Créer un export `.wpstudio` séparé, sans changer l'outil ZIP existant :
manifeste versionné, fichiers techniques nécessaires, dump nettoyé dans une copie,
versions du runtime, hashes et authentification du manifeste. Définir comment
figer les écritures pendant la capture. L'importeur doit reconstruire le site
sans disposer du dépôt Forge ou du chemin d'origine.

### 2. Docker existe, mais le runtime client n'est pas prêt

Forge génère un `DB_HOST` qui peut viser `host.docker.internal` et utilise des
outils MariaDB en conteneur pour contacter cette base externe. Il prépare aussi
des domaines `.code`, des certificats et une entrée dans `/etc/hosts`.

Le Compose du starter inspecté ne contient pas de service MariaDB. Apache publie
80/443 et Node 3000/3001 sans liaison explicite à loopback. Mailpit publie aussi
des ports fixes. Plusieurs projets ne pourront pas simplement utiliser ce même
Compose simultanément.

Studio devrait construire son propre Compose contrôlé : MariaDB et volumes par
projet, noms uniques, ports disponibles liés à `127.0.0.1`, configuration générée
et secrets locaux renouvelés. Ne pas exécuter directement un Compose reçu sans
contrôle. Écarter les services de développement inutiles chez le client.
Précompiler les assets dans le package peut éviter le watcher Node ; vérifier
les éventuels besoins de recompilation liés aux contenus avant de le supprimer.

### 3. La synchronisation Forge ne couvre pas la collaboration

Le snapshot de contributions actuel lit des contenus et leurs champs ACF bruts,
avec les IDs WordPress locaux. Il est limité à 1 000 contenus et à un payload
accepté de 8 Mio. Il inclut notamment brouillons et contenus privés : ce format
ne doit pas être publié directement.

La réconciliation existante protège certains brouillons et détecte des
collisions, mais le contrat inspecté ne contient pas les UUID inter-installations,
révisions attendues, curseurs, tombstones ou clés d'idempotence de Studio.
Il ne représente pas non plus un export canonique complet de tous les termes,
médias, relations, options et données de plugins.

Prendre cette logique comme référence métier, puis définir un protocole distinct.
Tester spécialement les relations ACF imbriquées et les références d'images :
elles peuvent contenir des IDs à remapper. Les données arbitraires de plugins
nécessiteront des adaptateurs ou une exclusion explicite.

### 4. Le starter ne dépend pas seulement d'une API JSON

Les templates PHP et ACF peuvent continuer à rendre les pages au moment du build.
Le JavaScript d'hydratation peut rester utilisable si les fichiers et leurs URLs
sont exportés correctement. Mais les interactions observées imposent des contrats
supplémentaires :

| Fonction observée | Dépendance | Adaptation à valider |
|---|---|---|
| Filtres (`assets/components/filters/filters.js`) | Fetch d'une URL de page, puis extraction d'un fragment HTML | Combinaisons finies pré-générées ou Worker fournissant un contrat de fragment compatible |
| Charger davantage (`assets/strates/strate-pushes-more/strate-pushes-more.js`) | Fetch de la page suivante et extraction de la liste | Export de toutes les pages nécessaires et conservation du balisage attendu |
| Contact (`inc/front/contact-form.php`) | Validation PHP, nonce WordPress, `wp_mail()` | Endpoint public dédié, protection anti-abus et service d'envoi |
| Exemple AJAX (`inc/ajax-methods.php`) | `admin-ajax.php` et nonce | Exclure si inutilisé ou porter le comportement |
| Maintenance (`inc/api/maintenance.php`) | Route REST personnalisée | Examiner son rôle et l'exclure de l'API publique si réservée à l'administration |

Les chemins PHP sont relatifs au thème du starter. Un nonce WordPress capturé
dans du HTML statique expirera : le formulaire ne peut pas conserver tel quel
son mécanisme actuel. Un endpoint JSON `/wp-json/wp/v2/news` ne remplace pas
automatiquement les réponses HTML attendues par les filtres.

L'inventaire des interactions réelles doit donc précéder la généralisation de
l'API publique. Pour le prototype, tester au moins un comportement existant du
starter en plus de l'endpoint REST de démonstration.

## Vérifications Cloudflare documentaires

Les points suivants sont confirmés par la documentation consultée à la date de
l'analyse, mais n'ont pas été testés sur un compte :

- Workers Static Assets permet d'associer fichiers et code à une version Worker.
  La propagation peut toutefois faire intervenir plusieurs versions dans les
  requêtes d'une page : conserver les assets nécessaires aux anciennes pages.
  [Documentation Static Assets](https://developers.cloudflare.com/workers/static-assets/).
- Un rollback Worker ne restaure pas les données des ressources liées. Le
  `release_id` immuable et les projections conservées dans D1/R2 sont donc une
  nécessité de conception, pas une fonctionnalité fournie par le rollback.
  [Documentation rollbacks](https://developers.cloudflare.com/workers/versions-and-deployments/rollbacks/).
- L'offre D1 gratuite est limitée à 10 bases par compte, 500 Mo par base et
  5 Go de stockage par compte. Avec deux bases distinctes par projet, le plafond
  théorique est cinq projets, avant préproduction ou bases supplémentaires.
  Cela borne un prototype ; ce n'est pas un dimensionnement d'agence.
  [Limites D1](https://developers.cloudflare.com/d1/platform/limits/).

Les tarifs complets, licences, limites Static Assets/R2, modalités de déploiement
et performances restent à vérifier pendant le prototype. Aucun coût nul ou gain
de performance n'est démontré par cette analyse.

## Ajustements proposés au README

Le README reste inchangé. Les précisions suivantes méritent d'y être intégrées
lorsque le périmètre du prototype sera arrêté :

1. Distinguer « Docker disponible dans Forge » de « runtime Studio autonome ».
   MariaDB hôte, domaines et ports actuels ne satisfont pas directement la cible.
2. Ajouter un contrat pour les interactions qui attendent du HTML, pas seulement
   les endpoints REST JSON ; inclure formulaires et expiration des nonces.
3. Rendre explicite la frontière du premier jalon : un éditeur, un site de
   démonstration et publication statique ; la collaboration reste un chantier
   ultérieur, avec son propre modèle de données.
4. Harmoniser la phase 0 prioritaire et l'ordre de la section 20 : commencer par
   l'aller-retour local, puis vérifier Cloudflare sur la même fixture, avant une
   interface complète ou un module Cloudflare étendu dans Forge.
5. Préciser le contenu indispensable à un package autonome : configuration PHP,
   version du cœur WordPress, dépendances Composer éventuelles, extensions PHP,
   plugins, mu-plugins, assets compilés et licence de redistribution applicable.

## Ordre de réalisation recommandé

1. Définir le schéma `.wpstudio` minimal et une fixture fictive avec page, CPT,
   taxonomie, ACF relationnel et média. Définir les exclusions.
2. Prouver l'export depuis Forge et l'import dans un environnement Docker distinct,
   avec MariaDB isolée. Vérifier wp-admin, contenu, médias, permaliens et rendu.
3. Générer les pages statiques et exécuter un audit : absence d'URLs locales,
   chemins d'assets valides, aucune donnée privée, pagination fonctionnelle.
4. Prouver Static Assets + une projection D1 + un média R2 + un endpoint REST et
   une interaction HTML du starter. Tester une deuxième release et son rollback.
5. Construire ensuite l'interface Studio, les mises à jour techniques et les
   reprises sur erreur. Traiter la synchronisation multi-administrateurs comme
   une étape distincte, après validation du modèle canonique.

Critère de passage : un site fictif doit être transportable sur une installation
isolée et consultable en version statique, sans dépendance au poste Forge.
La compatibilité générale, les performances et la distribution client ne pourront
être conclues qu'après ces essais. Aucun développement fonctionnel n'a été
engagé dans cette analyse.
