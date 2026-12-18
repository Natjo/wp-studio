# Prototype local — phase 0

Cette fixture WordPress sert à éprouver le build statique et Cloudflare.
L'[export statique et son test sans backend](STATIC.md) sont disponibles.
Un [prototype Cloudflare](../cloud/README.md) est également déployé. Il n'y a pas
encore d'application desktop ou d'exporteur `.wpstudio`. Forge n'est pas utilisé ou modifié. Le plugin de fixture n'est pas
le futur `wp-static-bridge`.

## Démarrer

Prérequis : Python 3.10+ et Docker avec Compose. Depuis la racine du projet :

```sh
python3 scripts/prototype.py up
```

La commande télécharge et vérifie ACF gratuit, crée les secrets locaux, choisit
un port disponible et démarre uniquement les services de la démonstration. Au
premier lancement, elle installe WordPress et les contenus fictifs. Aux lancements
suivants, elle conserve les contenus ; une fixture déjà initialisée n'est pas
réensemencée. Une base partiellement initialisée ou non vide sans marqueur est
refusée plutôt que remise à zéro.

Le port préféré est 8787 ; s'il est déjà occupé à l'initialisation, un autre port
est choisi. L'URL effective est affichée par la commande et conservée dans
`.local/demo/compose.env`. Une collision ultérieure de ce port provoque un échec
Docker ; aucun autre service n'est arrêté pour libérer le port.

Installation vérifiée le 15 décembre 2026 :

- Site : <http://127.0.0.1:8787/>
- Administration : <http://127.0.0.1:8787/wp-admin/>
- Actualités : <http://127.0.0.1:8787/actualites/>
- API : <http://127.0.0.1:8787/wp-json/wp/v2/news?per_page=2&page=1>

Compte local : `studio`. Pour consulter son mot de passe généré :

```sh
cat .local/demo/admin-password
```

Le mot de passe reste inchangé lors des relances ; si tu le changes dans
WordPress, le fichier initial ne sera pas actualisé. Il n'est jamais fourni sur
la ligne de commande ou écrit dans la documentation. `.local/` est ignoré par
Git ; le dossier de l'instance est privé (0700), les secrets en 0600.

## Contenu de la fixture

- Deux pages : accueil et à propos.
- CPT `news` : cinq actualités publiées, un brouillon et une actualité privée.
- Taxonomie `news_topic` : Atelier et Agence.
- Un PNG généré localement, avec ses tailles WordPress et son texte alternatif.
- ACF : sous-titre, image retournant un ID, relation et groupe avec relation imbriquée.
- UUID fixes dans les métadonnées protégées des dix entités de la fixture.
- Un thème PHP, ses cards et une pagination HTML de deux actualités par page.
- Un bouton JavaScript qui récupère la page HTML suivante et en extrait les cards.

Le bouton reproduit le type de contrat observé dans le starter ; il ne valide
pas encore la compatibilité du starter réel. Les champs Flexible Content et
Repeater ACF Pro, les langues, formulaires, sessions publiques et autres plugins
ne sont pas couverts. Les UUID fixes de démonstration ne constituent pas encore
un système général d'identité ou de synchronisation.

## Isolation et dépendances

Chaque instance possède son réseau Compose, ses deux volumes WordPress/MariaDB
et des noms dérivés du chemin de ce dépôt et du nom d'instance. MariaDB ne publie
aucun port sur le Mac. WordPress publie uniquement sur `127.0.0.1`. Aucun domaine,
certificat, fichier hosts ou serveur MariaDB existant n'est nécessaire.
Le script n'arrête ni ne supprime les conteneurs des autres projets.

Les images WordPress 6.8.3/PHP 8.3, MariaDB 11.4 et WP-CLI 2.12.0 sont verrouillées
par digest dans `compose.yaml`. Ces versions décrivent la fixture testée ; leur
validation pour une distribution client reste à faire. ACF gratuit 6.8.13.1 est
verrouillé par SHA-256 dans `dependencies.json` ; aucune licence ACF Pro du starter
n'est copiée. Le téléchargement officiel utilise une URL `latest` : si l'éditeur
modifie l'archive, le hash ne correspondra plus et une nouvelle installation
s'arrêtera. Il faudra alors examiner la nouvelle version et actualiser le verrou
explicitement, ou utiliser l'archive déjà vérifiée conservée dans le cache local.
Ne pas désactiver la vérification pour contourner ce refus.

Les sources du thème et du plugin sont montées en lecture seule. Les médias et
la base sont persistants dans les volumes Docker. Le premier démarrage nécessite
Internet pour les dépendances ; le site déjà installé fonctionne localement.
Les services ne sont pas configurés pour démarrer automatiquement après un
redémarrage de Docker. La commande `up` les relance.

## Vérifier

```sh
python3 scripts/prototype.py test
node tests/prototype-browser.mjs http://127.0.0.1:8787
```

Le second test nécessite Node 22+ et Chrome sur macOS ; `CHROME_BIN` permet de
spécifier un autre chemin d'exécutable. Adapter l'URL si le port est différent.
Chrome démarre headless avec un profil temporaire distinct du profil personnel,
qui est retiré après le test.

Résultats observés le 15 décembre 2026 :

- PHP : UUID uniques, média présent, relations et relation ACF imbriquée résolues.
- REST : pages de 2/2/1 actualités, totaux 5/3 et cinq IDs distincts ; ACF présent.
- Pagination REST hors limites : HTTP 400.
- Demande anonyme des statuts draft/private : HTTP 400 `rest_invalid_param` sur
  `status`, comportement réel de cette version WordPress à conserver comme contrat.
- Pages publiques, archives et taxonomies accessibles ; vraie 404 pour une route absente.
- Aucun marqueur de brouillon ou de contenu privé dans les réponses publiques testées.
- Initialisation répétée sans modification des posts ni de leurs métadonnées.
- Chrome : bouton chargé de 2 à 4 puis 5 cards, sans doublon ni exception JS.
- Syntaxe des fichiers PHP et JavaScript vérifiée.

Le rapport API est écrit dans `.local/demo/test-report.json`. Ces tests vérifient
la fixture avant édition manuelle ; modifier ou supprimer les contenus de test
peut faire échouer leurs assertions. Ils ne constituent pas un audit complet de
WordPress, un benchmark ou une preuve de compatibilité universelle.

## Arrêter et relancer

```sh
python3 scripts/prototype.py status
python3 scripts/prototype.py stop
python3 scripts/prototype.py up
```

`stop` conserve les volumes et les secrets. Aucun bouton de destruction ou reset
n'est prévu dans ce premier jalon. Pour une nouvelle fixture indépendante :

```sh
python3 scripts/prototype.py up --instance autre-demo
python3 scripts/prototype.py test --instance autre-demo
python3 scripts/prototype.py stop --instance autre-demo
```

## Prochain jalon

Les [fichiers statiques, la projection D1 et l'endpoint REST](../cloud/README.md)
sont déployés et testés. Le [cycle distant avec médias R2 et rollback est
validé](../cloud/MEDIA-RELEASES.md). L'export local ne nécessite aucun compte ou
token Cloudflare. Restent notamment l'import de packages et la compatibilité du starter réel.
