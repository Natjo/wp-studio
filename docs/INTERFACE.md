# Première interface de WP Static Studio

Application locale macOS en Tauri 2, reliée au prototype WordPress importé
`starter-validated`. Les deux vues utilisent les données du projet existant :
aucun contenu fictif ni résultat de publication simulé n'est substitué à l'état
réel. La vignette Lonsdale est une illustration du projet, pas une capture du site.

## Ouvrir Studio

L'application compilée est dans `.local/WP Static Studio.app`.
Pour la reconstruire et l'ouvrir depuis la racine du projet :

```sh
npm run studio:desktop
```

Pour compiler sans ouvrir : `npm run studio:build`.
Le lanceur utilise Python, Cargo et Xcode présents sur ce poste et génère une
application locale de développement. Elle dépend encore de ce workspace et
de ses outils ; ce n'est pas un installateur autonome signé ou notarié.
Les versions Rust et Tauri sont verrouillées dans `src-tauri/Cargo.lock`.

Une version navigateur utilisant le même moteur est aussi disponible :

```sh
npm run studio
```

Ouvrir http://127.0.0.1:8793/. Ce serveur est réservé au développement et n'est
pas nécessaire à la fenêtre native. Il ne sert que les trois fichiers de
l'interface et ses routes API fermées, sur l'adresse loopback.

## Parcours disponibles

La sidebar présente la pastille utilisateur avant le seul sélecteur de site,
sans carte `project-switch`, avatar de projet ni sous-titre. Les boutons
 d’environnement sont juste dessous ; seuls ceux déclarés dans la configuration
et rattachés à des sites enregistrés compatibles sont affichés. La date de
dernière publication précède l’entrée WordPress. Les badges « Site de test »,
« LOCAL » du pied et les textes « Votre espace de travail / Sur cet ordinateur »
sont supprimés. L’actualisation du statut reste en bas de la sidebar.

**Minifier le HTML** : interrupteur directement dans la sidebar, sans page
Options. Il conserve la préférence locale pour les prochains exports et ne
publie rien. Sa modification invalide une préparation précédente. Les sites
gérés par l’agence affichent l’option en lecture seule. La préférence reste
dans le fichier `export-options.json` de l’instance.

La page **Cloudflare** et son entrée de navigation sont supprimées. Les anciens
liens `#cloudflare` reviennent à WordPress. Les réglages Cloudflare restent du
ressort de la configuration et de l’outil agence ; les fonctions backend et les
associations locales existantes sont conservées sans appel distant déclenché par
une page de l’interface.

**Installer une évolution du site** : choisir le paquet `.wpstudio` fourni par
l’agence, consulter sa version et les fichiers concernés, puis installer
localement. Une sauvegarde et un essai sur une copie isolée précèdent le
remplacement du code. Les contenus, médias et comptes sont conservés.
Prévisualiser puis publier reste une action séparée. Le retour au code précédent
et la récupération d’une installation interrompue apparaissent lorsque
nécessaires. Voir le [contrat des mises à jour techniques](TECHNICAL-UPDATES.md).

**WordPress** : l’administration s’ouvre directement dans une WebView dédiée
de l’application macOS. Les pages, champs ACF et médias restent gérés par
WordPress. Le bouton « Prévisualiser » ouvre toujours la copie locale dans
le navigateur système. On peut démarrer ou arrêter les services existants. Le démarrage
ne crée pas de nouveau WordPress et ne réinitialise pas le contenu. Pour se
connecter, utiliser le compte local `studio` et le mot de passe déjà créé dans
`.local/starter-validated/admin-password`. Aucun mot de passe n'est renvoyé
à l'interface par le bridge.

**Publier mon site** : bouton directement dans la sidebar. Il prépare la copie
courante, exécute les contrôles locaux, dont Chrome, puis publie sur Cloudflare.
Les vérifications sont automatiques. La réussite n’est affichée qu’après
confirmation distante ; le gestionnaire conserve sa restauration automatique
en cas d’échec après le début du déploiement.
Le résultat de la dernière tentative de publication reste affiché sous le bouton
en cas d’échec, même après une actualisation du statut. Si la validation distante
échoue puis que la restauration est confirmée, le message précise que la version
précédente a été rétablie ; les options locales, dont la minification, restent
enregistrées. La dernière tentative est suivie séparément des tâches de statut
dans `.local/studio/last-publication-job.json`.

La date de dernière publication est affichée sous ce bouton. Elle est enregistrée
après la validation d’une publication, indépendamment des contrôles de statut.
Pour les versions antérieures à cet enregistrement explicite, l’interface utilise
la date du reçu immuable le plus récent parmi les publications vérifiées. Les
échecs ne deviennent pas la dernière publication ; restaurer une version ne
réécrit pas la date de dernière publication.

**Historique** : reçus réels des versions Cloudflare, distinction entre
version active, version vérifiée conservée et déploiement non confirmé.
Seules les versions vérifiées et non actives proposent une restauration.
Restaurer modifie la publication distante, sans modifier la copie éditoriale.
Une restauration peut être lancée même si WordPress local est arrêté.

Les opérations affichent une progression par étapes. Les contrôles
incompatibles sont désactivés pendant une opération. Les tâches et leurs
résultats sont conservés dans `.local/studio/jobs` ; fermer la fenêtre ne
coupe pas une publication en cours. Les contrôles périodiques lisent l'état
local enregistré ; un rafraîchissement explicite ou un retour dans la fenêtre
relance la vérification réelle du CMS et du site distant. Le retour au focus
ne déclenche pas ce rafraîchissement pendant l’édition WordPress, afin de ne
pas interrompre la saisie.

## Architecture et frontières

- `src/` : HTML, CSS et JavaScript sans dépendance frontend ni ressource tierce.
- `src-tauri/` : fenêtre native, vue WordPress et trois commandes IPC limitées :
  requêtes Studio, ouverture des destinations autorisées et affichage/masquage
  de la vue WordPress.
- `scripts/studio_bridge.py` : contrats fermés, état du projet et tâches en fond.
- `scripts/studio_server.py` : adaptateur navigateur du même bridge.
- `scripts/studio_desktop.py` : compilation et lancement local macOS.

L’interface Studio charge les assets embarqués. Les commandes vérifient le
label et l’origine de la WebView appelante. Les capabilities sont limitées à
la WebView `main`, pas à toute la fenêtre. La vue `wordpress` et les contextes
de prévisualisation ne reçoivent aucune permission Studio. Les destinations
externes s’ouvrent dans le navigateur système. Le frontend ne peut fournir ni commande shell, ni
chemin de fichier, ni URL arbitraire au moteur.

Le serveur de développement vérifie Host et Origin et exige un jeton de
session pour les POST JSON. Il ne donne aucun accès CORS et refuse les
pré-requêtes externes. Le jeton est propre au serveur local, sans rapport avec
les identifiants Cloudflare. Les tokens Cloudflare et les mots de passe
WordPress/base restent hors des réponses JSON et du frontend. Les journaux
techniques restent dans le répertoire privé local ; l'interface affiche des
messages d'erreur bornés.

Les tâches Studio sont sérialisées ; les publications et restaurations
utilisent également le verrou du gestionnaire de versions. Une erreur
interrompt la progression et déclenche une actualisation du statut. Un état
de restauration non confirmée est visible et bloque une nouvelle publication.

Les choix d'assets embarqués et de permissions IPC suivent la documentation
[Tauri de configuration](https://v2.tauri.app/reference/config/) et des
[capabilities](https://v2.tauri.app/security/capabilities/).

## Validation du 16 décembre 2026

- Compilation Cargo/Tauri réussie et application macOS créée.
- Fenêtre native ouverte : origine `tauri://localhost`, projet Lonsdale et
  copie locale accessible via le vrai IPC. Preuve de développement dans
  `.local/studio/native-smoke.json`.
- 50 tests Python réussis, dont les refus de commandes arbitraires, jobs
  concurrents, paramètres non autorisés, hôtes/origines externes, accès aux
  fichiers privés et remontée de secrets lors d'une erreur.
- Chrome : ouverture directe sur WordPress, bouton Publier dans la sidebar, date de publication, historique et responsive.
- Parcours réel via les boutons : publication confirmée sur le Worker de test,
  puis restauration confirmée de la version précédente.
- Capture de l'interface dans `.local/studio/interface.png`.

Commandes de vérification :

```sh
python3 -m unittest discover -s tests -p 'test_*.py'
node tests/studio-browser.mjs http://127.0.0.1:8793
```

Le test suivant modifie réellement le site de test :

```sh
node tests/studio-browser.mjs http://127.0.0.1:8793 --publish
```

Il publie la copie locale puis restaure la version active au début du test.
Il ne crée pas de nouveau contenu WordPress et ne touche pas à Forge.

## Périmètre restant

L’interface pilote les projets déjà installés et enregistrés, avec un sélecteur
et des états isolés. Le [parcours agence → client](AGENCY-CLIENT-DELIVERY.md)
définit la configuration automatique et la publication déléguée à réaliser.
Invitations, service d’autorisation,
synchronisation éditoriale partagée, Keychain, installation
autonome des dépendances, signature/notarisation et distribution sont des
étapes distinctes. La prévisualisation ouvre actuellement la copie WordPress
locale dans le navigateur ; elle n'embarque pas encore un serveur permanent
pour consulter l'artefact statique préparé.

## Administration intégrée et aperçu externe

L’entrée « Mon contenu » a été renommée « WordPress ». Dans l’application,
les liens « Modifier mon contenu » mènent à cette vue. Dans la version navigateur
de développement, l’administration continue de s’ouvrir dans un onglet externe.

La vue native WordPress est conservée et masquée quand on change d’onglet
Studio : la navigation et la saisie en cours ne sont pas rechargées. Sa taille
suit l’espace disponible dans l’interface. Les opérations incompatibles la
masquent temporairement ; « Actualiser WordPress » est une action explicite.
Une WebView top-level dédiée est utilisée, sans retirer les en-têtes de
sécurité WordPress pour l’embarquer dans une iframe.

Seules l’administration et la connexion de l’origine locale du projet restent
à l’intérieur de cette vue. Les liens du site, les aperçus et les liens web
externes partent dans le navigateur. Les URL de fichier et protocoles arbitraires
ne sont pas transmis à `open`.

Le bouton de prévisualisation du Classic Editor envoie d’abord un formulaire
POST dans un nouvel onglet. Un contexte natif invisible sans permission laisse
ce POST aboutir, puis transmet la redirection d’aperçu au navigateur ; il ne
remplace pas ce POST par une navigation GET. Les aperçus de brouillons nécessitent
une connexion WordPress dans le navigateur externe, qui possède sa propre session.

Le projet utilise un profil WKWebView dédié sur macOS 14 et suivants. Le
comportement « Se souvenir de moi » de WordPress est conservé. Aucune connexion
automatique permanente ni transfert de mot de passe vers l’interface Studio
n’a été ajouté. Le remplissage de connexion des tests natifs est limité à un
mode de développement explicite, absent du frontend et désactivé au lancement
normal de l’application.

La création de cette vue utilise l’API multi-WebView, activée par la feature
`unstable` de la version Tauri épinglée. Les permissions ciblent uniquement
`webviews: ["main"]`, conformément aux
[recommandations Tauri pour les fenêtres multi-WebView](https://v2.tauri.app/reference/acl/capability/).

### Vérification de l’intégration WordPress

Le contrôle dans la fenêtre macOS a confirmé la connexion réelle, l’affichage
de l’éditeur ACF, l’ouverture du dialogue de médiathèque et le refus des trois
commandes Studio depuis la WebView WordPress. Après une connexion avec
« Se souvenir de moi », un redémarrage n’a pas nécessité de nouvelle saisie.
Le bouton natif de prévisualisation du Classic Editor a terminé son POST et
ouvert son aperçu dans le navigateur. La révision éditoriale est identique
avant et après le contrôle.

50 tests Python et 3 tests Rust passent. Le compte rendu natif est dans
`.local/studio/wordpress-integration-report.json`. Les sauvegardes privées
éventuellement créées pour le contrôle restent dans
`.local/studio/wordpress-check/` et ne sont ni servies ni publiées.
L’application a été rouverte en mode normal à la fin de la vérification.

L’administration WordPress occupe toute la fenêtre hors sidebar, du haut
jusqu’en bas, sans barre supérieure, padding, bordure ni titre intermédiaire.
Les commandes Actualiser WordPress, Prévisualiser et Arrêter/Démarrer la copie
locale sont regroupées sous l’entrée WordPress dans la sidebar.

### Hauteur native et progression dans la sidebar

Le loader et les retours d’opération sont regroupés dans la sidebar. Leur
apparition ne réduit plus la zone WordPress. La WebView suit la hauteur de
la fenêtre native et son bord droit, plutôt qu’une hauteur DOM transitoire.
Le contrôle macOS mesure une vue de 1052 × 900 dans une fenêtre de 1280 × 900,
avec une sidebar de 228 px : écart inférieur et droit de 0 px. La même hauteur
est conservée dans le contrôle frontend avant, pendant et après le loader.
Le test de régression couvre explicitement une ancienne hauteur réduite de
86 px. Quatre tests Rust passent.

Le lanceur remplace le binaire atomiquement et applique une signature ad hoc
locale au bundle de développement. Cela ne constitue pas une signature de
distribution ni une notarisation ; le remplacement n’écrase pas le binaire
en mémoire d’une instance déjà ouverte.

La vue d’ensemble est supprimée. Studio s’ouvre directement sur WordPress ;
les anciennes URL `#overview` et les routes inconnues sont ramenées à `#wordpress`.

L’avatar utilisateur précède désormais le sélecteur. Le bouton d’actualisation
du statut reste en pied de sidebar ; le badge « Site de test » est supprimé.

La page Publication est supprimée. Les routes anciennes `#publication`
reviennent à WordPress sans déclencher de publication.

Sur macOS, la fenêtre principale utilise `TitleBarStyle::Transparent` : dans la
version verrouillée de Tauri, ce style désactive le contenu sous la barre de titre,
contrairement au style `Visible`. Les vues Studio et WordPress occupent donc la
zone de contenu sous les contrôles natifs. Aucun décalage fixe n’est ajouté dans
le CSS de WordPress. Le contrôle natif a mesuré une barre de titre séparée de
32 px, une vue WordPress de 1052 × 900 px pour une zone de contenu 1280 × 900 px,
et aucun écart inférieur ou droit (`.local/studio/wordpress-layout.json`).

La progression d’une publication (`publish`, en attente ou en cours) apparaît
maintenant dans une modale native HTML, centrée sur la fenêtre avec fond assombri,
étape, barre et pourcentage. Le loader de sidebar est masqué pour cette opération.
Le dialogue garde le focus et ne se ferme pas par Échap ou clic extérieur pendant
le travail. Il se ferme automatiquement lorsque le job termine, y compris en
échec ou après interruption ; le résultat reste dans les messages habituels.
La vue WordPress native est masquée pendant le job et revient à la fin. Les autres
opérations gardent la progression en sidebar. Le test Chrome simule les réponses
de statut d’une publication sans lancer de déploiement et vérifie l’ouverture,
la progression, Échap et la fermeture ; capture `.local/studio/publication-modal.png`.


Le bloc du projet est désormais un sélecteur des [sites enregistrés](MULTISITE.md).
Il est désactivé pendant une opération. Le changement charge le nouvel historique,
la date de publication et les réglages, et masque la vue WordPress précédente.
Chaque projet conserve son profil WordPress ; la connexion du site historique
reste compatible. Une tâche ou un paquet porte l’identité du site d’origine et
ne peut pas être exécuté sur celui sélectionné entre-temps. Un seul site figure
actuellement dans le registre réel ; le parcours A → B → A est testé avec des
projets temporaires distincts. L’[interface d’import](ADDING-SITE.md) est disponible pour les paquets initiaux
signés v2.


**Ajouter un site** est la dernière entrée du menu des sites et reste disponible sur l’état vide de Studio.
Sa [fenêtre d’import](ADDING-SITE.md) affiche le nom et l’adresse du paquet signé,
les versions et les prérequis, puis demande confirmation. L’installation a sa
propre progression modale. Le projet est sélectionné après vérification ; s’il
existe déjà, il est ouvert sans restaurer sa base ou remplacer sa configuration.
La vue WordPress native est masquée pendant la fenêtre d’import et retrouvée à
sa fermeture.

Les retours d’action apparaissent dans une notification centrée en haut :
réussite pendant 7 secondes, erreur pendant 15 secondes, fermeture manuelle
possible. Le clavier conserve son focus. Le même rendu est injecté dans la vue
WordPress native, sans masquer l’administration ni lui donner de permissions
Studio. Les messages sont insérés comme texte, jamais comme HTML. Les alertes
persistantes de publication et les progressions modales restent disponibles.
Vérification : `node tests/notifications-browser.mjs http://127.0.0.1:8798/tests/notifications.html`
avec un serveur statique temporaire à la racine du dépôt.

**Utiliser WordPress sans Docker** apparaît pour une ancienne copie quand le
[moteur natif](NATIVE-RUNTIME.md) est disponible. La fenêtre demande d’enregistrer
les saisies WordPress avant la sauvegarde et le contrôle d’une copie native.
La progression occupe la fenêtre modale, et la vue WordPress est masquée pendant
la migration. Une interruption propose **Rétablir WordPress**. Les nouveaux
imports privilégient le moteur natif compatible.

Le sélecteur de sites est un menu personnalisé : le projet actif est coché et
**Ajouter un site** est sa dernière entrée. Le bouton séparé dans la sidebar a
été retiré ; l’ajout ouvre la même fenêtre d’import signé. Le menu prend en
charge le clavier (flèches, Début/Fin, Entrée, Échap et saisie du nom), se ferme
au clic extérieur et reste dans la sidebar quand WordPress natif est visible.
