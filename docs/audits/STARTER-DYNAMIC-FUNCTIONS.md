# Inventaire des fonctions dynamiques du starter

Audit du 18 décembre 2026, effectué en lecture seule sur :
`/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027`.

HEAD : `8710d3561acef116ef8236d343e9607e8dc266dc`. Le worktree comporte cinq
fichiers suivis modifiés ; cet inventaire porte sur les fichiers présents,
pas uniquement sur le commit. Aucun fichier du starter n’a été modifié.

Il s’agit d’une analyse du code PHP, des sources JavaScript et de leurs README.
La base, les pages effectivement configurées et les extensions activées n’ont
pas été interrogées. « Présent » désigne donc une capacité disponible dans le
code ; sa présence sur un site dépend de ses templates, contenus et extensions.
Les cibles statiques ci-dessous sont des adaptations proposées, pas des
fonctionnalités Cloudflare nouvellement implémentées ou validées ici.

Périmètre confirmé par le développeur : **EZFilters n’est pas utilisé et
l’action AJAX d’exemple est exclue**. Aucun portage de ces deux éléments n’est
prévu. Le starter peut être adapté pour les contrats de publication statique.

## Fonctions utilisées par les visiteurs

| ID proposé | Fonction | Entrée et résultat actuels | Dépendance serveur après export |
| --- | --- | --- | --- |
| `search.global` | Recherche sur tout le site | GET `s=…`, résultats HTML regroupés par type, compteur et pagination | Requêtes libres : index exporté et recherche à exécuter dans le navigateur ou un Worker |
| `listing.taxonomies` | Filtrage par taxonomie | GET sur la page du listing ; slugs simples ou multiples ; combinaisons AND/OR selon configuration | Moteur de requêtes nécessaire pour les combinaisons non pré-générées |
| `listing.acf` | Recherche et filtres sur champs ACF | Champs déclarés dans la configuration : texte, sélection, cases, nombres, dates et intervalles | Capacité disponible dans le helper ; champs et opérateurs publics à déclarer par projet |
| `listing.sort` | Tri des résultats | `filter_sort` par défaut ; date ascendante/descendante, titre A–Z/Z–A dans les hubs fournis | À traiter avec les autres paramètres du listing, ou à pré-générer pour un nombre fini de variantes |
| `listing.pagination` | Pages suivantes d’un hub ou d’une recherche | Pages HTML ; `/page/N/`, paramètre de page configurable et variantes de chemins lisibles | Pagination simple pré-générable ; pagination d’une recherche ou combinaison filtrée liée au moteur de requêtes |
| `listing.load_more` | Bouton « Voir plus » d’une strate | GET `pushes_more_N=page`, récupération de la page HTML et ajout des cards du lot suivant | Exporter les lots avec une résolution des paramètres, ou fournir une réponse dynamique équivalente |
| `forms.contact` | Envoi du formulaire de contact | POST REST `/wp-json/starter/v1/contact` ; repli POST sur le permalien de la page ; envoi par `wp_mail()` | Endpoint d’écriture et service d’envoi nécessaires ; validation et protection contre les abus à définir |
| `i18n.wpml` | Sélection de langue et contenus traduits | Liens de langues, traductions et requêtes filtrées par WPML lorsque présent | Liens et pages traduites exportables ; langue également à prendre en compte dans recherche, filtres et lots |

### 1. Recherche globale

Sources : [search.php](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/web/wp-content/themes/starterkit-lonsdale-2027/search.php:5),
[inc/config/search.php](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/web/wp-content/themes/starterkit-lonsdale-2027/inc/config/search.php:3).

Le template réutilise la requête principale WordPress via `Theme_Listing`.
Il groupe les résultats par type, affiche leur nombre et une pagination.
La recherche concerne les types publics non exclus, avec exclusion des
pièces jointes et des types cachés par le thème. Elle peut être désactivée
avec `THEME_ENABLE_SEARCH` ; le fallback du thème est `true`.

Le rafraîchissement JavaScript attend une **page HTML complète**, pas une
réponse REST JSON. Le futur adaptateur devra conserver ce contrat ou adapter
explicitement le front. Les termes arbitraires ne peuvent pas tous être
pré-générés sous forme de pages.

### 2. Listes, filtres, tris et pagination

Sources : [theme_build_filters_context](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/web/wp-content/themes/starterkit-lonsdale-2027/inc/front/filters.php:75),
[Theme_Listing](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/web/wp-content/themes/starterkit-lonsdale-2027/inc/front/filters.php:725),
[module filters](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/assets/components/filters/filters.js:98).

Le même moteur alimente `search.php`, `template-hub.php`,
`template-hub-filters.php` et `template-hub-filters-sidebar.php`. Il résout le
CPT depuis l’archive, un paramètre explicite ou le champ `hub_post_type`.
Les requêtes de listing créées par le helper visent les contenus publiés.

Contrats repérés :

- Recherche locale au listing : `filter_search` par défaut ; recherche native
  WordPress ou recherche dans des champs ACF explicitement déclarés.
- Facettes : noms des taxonomies et valeurs de type slug ; sélection multiple
  et relations configurables.
- Filtres ACF : texte, sélection, cases à cocher, radios, nombres, dates,
  intervalles ; comparaisons `=`, `!=`, `LIKE`, `NOT LIKE`, `>`, `>=`, `<`, `<=`.
  Les hubs fournis ne déclarent pas directement de `acf_filters` : cette
  capacité du helper est à distinguer d’un filtre réellement utilisé.
- Tri : options autorisées configurées côté PHP. Les hubs de filtres fournis
  déclarent les quatre variantes date/titre. Le helper ne doit pas devenir
  une API acceptant un champ ou une expression SQL arbitraire.
- Pagination : taille de page, nombre de résultats et nombre total de pages ;
  paramètres `page` pour le hub simple, `hub_page` pour les hubs filtrés et
  `paged` par défaut du helper.
- Chemins lisibles : `/…/filters/nom/valeur/…`, en plus des query strings.

Le module JS fusionne les formulaires du même groupe et envoie un GET avec
`X-Requested-With: XMLHttpRequest`. La réponse reste la page HTML complète :
il en extrait la région de résultats et les formulaires correspondants,
actualise le titre et l’URL, gère `popstate`, puis émet `filters:updated`.
Une réponse JSON substituée sans adaptation ne fonctionnerait pas.

Ces fonctions forment une famille à normaliser ensemble, plutôt que quatre
services indépendants : description du listing, filtres autorisés, tri,
pagination, langue et forme de la réponse.

### 3. « Voir plus »

Sources : [template de la strate](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/web/wp-content/themes/starterkit-lonsdale-2027/template-parts/strates/strate-pushes-more.php:4),
[requête partagée](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/web/wp-content/themes/starterkit-lonsdale-2027/inc/front/methods.php:311),
[module JavaScript](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/assets/strates/strate-pushes-more/strate-pushes-more.js:18).

Chaque instance possède un identifiant déterminé par son ordre dans la page.
Le paramètre `pushes_more_N` sélectionne un lot ; taille par défaut 3, bornée de
1 à 12. Le classement est par date décroissante. Un élément supplémentaire
permet de déterminer s’il reste un lot à charger.

Le front extrait les cards de la même instance dans la réponse HTML et les
ajoute à la liste existante. Il actualise ou retire le lien suivant et conserve
une navigation classique en repli. Servir systématiquement le même fichier pour
toutes les query strings ne suffit donc pas. Le futur contrat doit identifier
la page, l’instance de strate, le type, la taille du lot et la langue.

### 4. Formulaire de contact

Sources : [traitement PHP](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/web/wp-content/themes/starterkit-lonsdale-2027/inc/front/contact-form.php:190),
[template](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/web/wp-content/themes/starterkit-lonsdale-2027/template-contact.php:8),
[module JavaScript](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/assets/pages/template-contact/template-contact.js:48).

Le template fourni active AJAX. Champs obligatoires : nom, e-mail, message et
`consent=1`. Téléphone et objet sont facultatifs. Le serveur attend aussi un
nonce `contact_nonce` lié à `theme_contact`. La réponse REST est
`{success, message}`, avec statut 200 ou 422. Le repli classique attend
`contact_action=send` puis redirige après succès vers `?contact=sent`.
Le destinataire provient, par défaut, de l’adresse administrateur WordPress.

Deux points à traiter avant toute déclaration de compatibilité :

1. Le [filtre REST global](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/web/wp-content/themes/starterkit-lonsdale-2027/inc/config/security.php:51)
   n’autorise anonymement que `/starter/v1/maintenance`. Il n’exempte pas le
   contact, malgré la déclaration publique de cette route. Sans autre filtre
   modifiant ce résultat, le POST REST d’un visiteur est refusé. Le front ne
   passe au POST classique que sur exception réseau/lecture JSON, pas sur une
   réponse JSON de refus normale. Ce constat est issu du code, sans envoi réel.
2. Le nonce WordPress généré dans un HTML exporté finit par expirer. Sa
   validation dépend de WordPress ; elle n’est pas directement transférable à
   un Worker. La classe de contact ne fournit pas elle-même de CAPTCHA,
   honeypot ni limite de débit. Le helper anti-abus de `ajaxExample` n’est pas
   appelé par ce formulaire.

L’endpoint public, le destinataire, le prestataire d’envoi, les messages,
le repli sans JS et la politique anti-abus devront être explicitement déclarés.
La configuration SMTP `mailpit` de `functions.php` est réservée au local.

### 5. Multilingue

Source : [getLanguages](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/web/wp-content/themes/starterkit-lonsdale-2027/inc/helpers/navigation.php:3).

La navigation récupère les langues et liens via WPML, et les requêtes des
listings et des remontées ne suppriment pas les filtres de langue WordPress.
Il faut inventorier les langues actives, les équivalences d’URL, les traductions,
les menus et les variantes de recherche/listing. Le sélecteur de langues peut
rester une navigation HTML lorsque toutes ses cibles sont exportées. Les modes
par domaine éventuels restent à vérifier sur l’instance active.

### Adaptations proposées : ACF et WPML

Les champs ACF servant uniquement au rendu des pages sont déjà consommés par
WordPress lors de la génération. Ils ne nécessitent pas de moteur ACF public.
Le travail spécifique porte sur les filtres interactifs :

- Déclarer chaque listing et ses champs publics, types, valeurs autorisées,
  opérateurs, tris et taille de page dans une configuration commune.
- Exporter uniquement les contenus publiés et les données nécessaires aux
  résultats ; normaliser nombres, dates, tableaux de choix et relations plutôt
  que reproduire les valeurs PHP sérialisées ou exporter tous les postmeta.
- Produire les cards HTML côté WordPress pour conserver le rendu du thème.
- Adapter le module `filters.js`, qui attend aujourd’hui une page HTML entière,
  au contrat choisi pour les résultats, compteurs, facettes et pagination.
- Choisir le moteur selon le volume : index public et filtrage navigateur pour
  un petit catalogue ; Worker et index adapté pour des requêtes côté serveur.
  D1 est une option à évaluer, pas un prérequis. Pré-générer les variantes reste
  possible si leur nombre est borné. Prévoir explicitement navigation sans JS
  et indexation des variantes si le projet les exige.

WPML reste dans WordPress pour l’édition et la génération. Le compagnon devra
extraire les langues actives, les URL de traduction et les correspondances
entre contenus et termes traduits. La publication devra :

- Inclure les pages de chaque langue, leurs menus, canonical, hreflang et
  sitemaps, avec des URL publiques cohérentes.
- Séparer ou identifier par langue les données des listings et de recherche.
- Conserver la langue dans les filtres, tris, pagination et « Voir plus » ;
  utiliser les termes traduits et définir le comportement des traductions
  absentes. Le changement de langue doit pointer sur l’équivalent disponible.
- Traiter la forme d’URL réellement configurée : sous-répertoire ou domaine
  de langue, avec configuration des domaines publics si nécessaire.

Répartition proposée : le **starter** déclare les listings et gère leur interface ;
le **plugin compagnon** extrait et normalise les données ACF/WPML ; **Studio**
publie et contrôle les fichiers et services nécessaires ; le **Worker**, s’il
est retenu, exécute les requêtes sur les seules données publiques exportées.
Ces adaptations ne sont pas encore implémentées. Un premier listing filtré,
avec pagination et deux langues si WPML est activé, servira de validation.

## Points techniques supplémentaires

| Élément | Constat | Traitement dans le futur inventaire |
| --- | --- | --- |
| `ajaxExample` | Action `admin-ajax.php` publique et authentifiée ; nonce, honeypot, compteurs en transients ; aucun appelant trouvé dans les sources JS du front | Exclue du périmètre à la demande du développeur |
| `ParamsData` | `ajaxUrl` et nonce injectés globalement par `functions.php` ; aucun consommateur repéré dans les sources JS du front inspectées | Déclarer ses consommateurs réels avant export ; éviter de garder une dépendance fictive à WordPress |
| EZFilters | Plugin présent avec `action=ezfilters_search` et réponse JSON contenant HTML, URL, compteurs et, éventuellement, hreflangs | Non utilisé, exclu du périmètre à la demande du développeur |
| API REST WordPress | Les CPT du thème ont `show_in_rest=false`, les taxonomies `true`, mais le filtre global limite l’accès anonyme | Ne pas présumer que le front consomme `/wp-json/wp/v2/…` ; aucun appel de ce type repéré dans ses sources JS |
| Maintenance | GET `/wp-json/starter/v1/maintenance`, accès administrateur ou clé dédiée ; informations de versions et vérification des mises à jour | Fonction d’exploitation privée, à conserver côté WordPress/outillage agence |

Sources complémentaires : [AJAX d’exemple](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/web/wp-content/themes/starterkit-lonsdale-2027/inc/ajax-methods.php:3),
[configuration JS globale](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/web/wp-content/themes/starterkit-lonsdale-2027/functions.php:114),
[EZFilters AJAX](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/web/wp-content/plugins/ezfilters/includes/class-ezfilters-ajax.php:21),
[maintenance](/Users/j.martin/Documents/sites/natjo/starterkit-lonsdale-2027/web/wp-content/themes/starterkit-lonsdale-2027/inc/api/maintenance.php:3).

## Dynamique dans le navigateur, sans PHP requis chez le visiteur

Accordéons, sliders, menus, modales, sélection de champs, validation visuelle,
animations de texte, défilement et hydratation sont des interactions JS.
Elles ne justifient pas, seules, un endpoint Cloudflare.

Lottie récupère des fichiers d’animation par `fetch` : ce sont des ressources à
copier et servir. Le composant vidéo utilise des vidéos locales ou des iframes
YouTube/Vimeo : les ressources et services externes restent à recenser, mais
leur présence n’impose pas de WordPress public.

Les remontées automatiques sans « Voir plus », menus, strates ACF, fil d’Ariane
et métadonnées SEO sont calculés par PHP lors du rendu. Ils peuvent être figés
lors de la génération ; une modification de leurs données exige une nouvelle
publication. Les sitemaps/robots et variantes SEO devront être inclus dans
l’inventaire d’URL du projet, en fonction des plugins réellement activés.

## Administration et préparation — hors du site public

- Outils du thème : analyse et nettoyage de médias, export/import de base,
  export de médias ; actions réservées à l’administrateur.
- `wp-static` : génération, export ZIP, cache, réglages, opérations par lots et
  planification des régénérations.
- `wp-webp` : conversion, profils et tailles d’images, nettoyages et génération
  par lots. Les fichiers produits sont exportables ; ces traitements restent
  dans le WordPress de préparation.
- ACF, interfaces de traduction, authentification, prévisualisation des
  brouillons et outils des extensions restent dans le CMS privé.
- Les commentaires et les flux sont désactivés dans le code du thème audité.
  Aucun panier, paiement ou espace membre personnalisé n’a été repéré dans ce
  thème ; les extensions tierces ne sont pas déclarées intégralement auditées.

## Suite proposée pour le plugin compagnon

Commencer par quatre contrats : **recherche**, **listing** (facettes, ACF, tri,
pagination et lots), **contact**, **langues**. Les pages qui les utilisent
référencent une configuration précise : paramètres autorisés, données publiques,
rendu attendu, langue et stratégie de publication.

La prochaine vérification sera un parcours navigateur sur un WordPress actif
avec ces templates : observer les URL réellement appelées, les réponses et les
instances de modules présentes. Cela permettra de passer de « capacité présente
dans le code » à « fonction utilisée sur ce site ». Aucun diagnostic de réussite
Cloudflare n’est déduit du seul présent inventaire.
