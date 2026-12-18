# Starter, Forge et Studio — reprise du chantier

Décisions du 18 décembre 2026. **Chantier mis de côté pour se concentrer sur le
starter et Forge.** Ce document conserve la direction retenue et les étapes de
reprise. Il décrit une architecture cible : les adaptations génériques et les
destinations supplémentaires ne sont pas encore implémentées.

## Objectif

Développer un site WordPress normalement avec le starter, préparer sa livraison
dans Forge, puis permettre au client de modifier ses contenus dans WordPress
local et de publier depuis Studio. Pour les fonctions standards du starter,
aucun développement spécifique au projet ne devrait être nécessaire, au-delà
de leur configuration. Les fonctions sur mesure nécessitent un diagnostic et
éventuellement un adaptateur.

## Répartition retenue

| Élément | Responsabilité cible |
| --- | --- |
| Starter | Templates et cards, interface des fonctions, déclaration des listings et de leurs données publiques |
| Forge | Configuration développeur, diagnostic, préparation du site pour Studio et choix de destination |
| Moteur commun d’export | Chargement de WordPress, extraction des données, génération et validation des artefacts ; utilisable par Forge et Studio |
| Studio | WordPress local pour le client, prévisualisation et publication selon la configuration livrée |
| Hébergement public | Fichiers statiques et, selon les besoins, services de recherche ou de formulaire |

La configuration technique reste côté développeur. Son interface dans Forge et
les droits du client restent à définir. Aucun changement dans Forge n’a été
effectué pour concrétiser cette direction.

## Plugin compagnon : optionnel

La première proposition utilisait une extension WordPress `wp-static-bridge`.
La direction retenue est désormais de placer l’interface dans Forge et de
distribuer la logique d’export avec les outils. Des scripts exécutés via WP-CLI
peuvent charger WordPress, ACF et WPML pour extraire les données et rendre les
templates, sans imposer une extension supplémentaire.

Studio doit embarquer ou pouvoir appeler le même moteur : chaque publication
après une modification du client doit être possible sans Forge. Un plugin
reste envisageable pour un WordPress distant ou un diagnostic dans wp-admin,
mais n’est pas un prérequis du parcours local.

Le fonctionnement normal ne nécessite **aucune IA** : déclarations explicites,
adaptateurs connus et contrôles reproductibles. Une IA peut aider au
développement d’un adaptateur spécifique, sans intervenir à la publication.

## Fonctions du starter à harmoniser

Voir l’[audit du code existant](audits/STARTER-DYNAMIC-FUNCTIONS.md).
**EZFilters et l’AJAX d’exemple sont exclus du périmètre.** Le starter peut être
modifié pour établir ce socle, en préservant les travaux existants.

| Fonction | Travail proposé |
| --- | --- |
| `Theme_Listing` | Contrat commun : identifiant stable, contenus, filtres, tris, pagination, langue et stratégie de résultats |
| Filtres ACF | Déclaration des seuls champs publics ; types et opérateurs autorisés ; normalisation dates, nombres, choix et relations |
| Recherche | Définition des types et champs recherchables, du classement et du regroupement attendus |
| JavaScript des filtres | Séparer la récupération des résultats de leur affichage ; garder une interface commune aux différentes sources |
| « Voir plus » | Réutiliser le contrat de listing et des identifiants stables, indépendants de l’ordre des strates |
| URL et navigation | Construction et lecture communes des paramètres, langue, pagination, URL partageables et historique navigateur |
| WPML | Export par langue, correspondances des contenus et termes, menus et URL traduites ; canonical, hreflang et sitemaps |
| Contact | Validation et envoi séparés, service configurable, protections contre les abus ; vérifier le blocage REST anonyme relevé par l’audit |

Les champs ACF servant au rendu d’une page sont calculés lors de la génération.
Ils ne nécessitent pas ACF sur l’hébergement public. WPML reste également dans
le WordPress de préparation ; pages et données publiques traduites sont exportées.
Les langues actives et le mode d’URL doivent être lus dans le projet réel.

## Séparer récupération et affichage

Actuellement, le JavaScript des filtres demande une page HTML complète à
WordPress, en extrait les formulaires et résultats, puis remplace ces blocs.

La cible est une interface de récupération commune, par exemple :

```js
const results = await source.load(state);
renderResults(results);
```

La réponse pourrait contenir `resultsHtml`, `filtersHtml`, `total`, `page`,
`totalPages` et `url`. Ce schéma est indicatif, pas une API finalisée. Il faudra
préciser les facettes, titre de page, pagination et erreurs.

Trois sources possibles :

- WordPress : extraction des blocs de la réponse HTML actuelle.
- Index statique : filtrage dans le navigateur des données exportées et
  assemblage des cards préparées à la publication.
- Worker/API : traitement des paramètres sur les données publiques exportées.

L’affichage commun gère les blocs, l’URL, le chargement, les erreurs et la
réinitialisation des composants. Les templates utilisant `Theme_Listing`
doivent conserver autant que possible leurs appels et leur rendu. La
compatibilité reste à tester, notamment sans JavaScript, avec précédent/suivant,
plusieurs listings et plusieurs langues.

## Destinations configurables dans Forge

| Destination | Mode cible | Contraintes |
| --- | --- | --- |
| Cloudflare | Export statique ; Worker, R2 ou D1 selon les besoins | Ces services ne sont pas tous obligatoires pour chaque projet |
| GitHub Pages | Export statique, index et filtres dans le navigateur | Pas de PHP ni d’API applicative hébergée avec les fichiers ; contact via service externe |
| Serveur classique | WordPress complet ou export statique, à distinguer dans la configuration | Le mode WordPress conserve le backend ; le mode statique utilise les mêmes adaptations que les autres destinations |

GitHub comme dépôt de code est distinct de GitHub Pages comme hébergement.
Un index JSON et des cards exportées peuvent suffire à la recherche, aux filtres,
au tri et à la pagination d’un petit site : aucune base publique n’est imposée.
Pour un volume important ou des besoins particuliers, évaluer une API et un
stockage adaptés, avec une destination compatible ou un service externe.

L’adaptateur GitHub Pages devra notamment gérer le chemin de base
(`/nom-du-repo/` ou domaine personnalisé), les assets et liens internes, les
URL de navigation et la page 404. Le comportement des routes de listings devra
être testé sur cet hébergement ; une réécriture serveur n’est pas présumée.

Prévoir un socle statique commun, puis des capacités optionnelles par
destination. Forge doit signaler les incompatibilités avant livraison ; un
changement de destination peut demander une autre stratégie pour une fonction.
Cloudflare reste la première destination à consolider.

## Installation et usage visés

1. Le développeur crée le site avec les fonctions standards du starter.
2. Forge lit les déclarations, affiche le diagnostic et recueille les réglages
   manquants : champs publics, contact, destination et environnements.
3. La livraison apporte code versionné, base initiale et médias. Le dépôt seul
   ne contient généralement pas les contenus WordPress.
4. Studio installe la copie locale et reçoit la configuration de publication.
5. Un premier export vérifie pages, données, langues et fonctions interactives.
6. Le client modifie dans WordPress, prévisualise, puis publie depuis Studio.

Une publication régénère les index et fragments nécessaires aux nouveaux
contenus. Une mise à jour technique du code est distincte d’un remplacement de
la base éditoriale ; elle doit préserver les saisies du client.

Le [contrat Git et paquets](GIT-AND-PACKAGES.md) reste une référence pour la
livraison. Sa proposition de plugin obligatoire est remplacée par la direction
décrite ici. `.wpstudio` reste une variante portable, pas une obligation de
publication. Le travail de paquet Andera reste également mis de côté.

## Ordre de reprise

1. Dans le starter, fixer le contrat de `Theme_Listing`, les déclarations de
   champs et les identifiants stables ; conserver le comportement WordPress.
2. Séparer récupération et affichage avec la source WordPress actuelle pour
   vérifier l’absence de régression.
3. Développer le moteur d’export commun et le mode index statique sur un cas
   simple : filtres ACF/taxonomies, recherche, tri, pagination et « Voir plus ».
4. Valider ce cas dans deux langues si WPML est activé, ainsi que les URL et le SEO.
5. Ajouter le diagnostic et la configuration dans Forge, puis leur consommation
   par Studio sans dépendance à Forge pendant les publications.
6. Consolider contact et publication Cloudflare, puis ajouter GitHub Pages et
   les modes serveur classique avec leurs contrôles de compatibilité.

Au redémarrage, relire l’état réel du code : ce document ne garantit pas que
les travaux futurs du starter et de Forge suivent déjà ces contrats. Aucune
implémentation ni publication externe n’a été effectuée pour cette synthèse.
