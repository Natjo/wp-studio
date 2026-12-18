# Registre et sélection des sites

Le sélecteur au-dessus de WordPress affiche les projets installés et enregistrés.
Le site actif est conservé dans `.local/studio/sites.json` et retrouvé au prochain
lancement. Le projet existant est enregistré automatiquement ; aucun second
projet, WordPress ou compte Cloudflare n’est créé à cette occasion.

La sélection charge les informations, liens, réglages, dernière publication et
historique du projet choisi. Les services WordPress se pilotent ensuite depuis
« Démarrer la copie locale » ou « Arrêter la copie locale ». La sélection ne
modifie pas le contenu et ne déclenche pas de déploiement. Elle conserve les
services déjà démarrés.

Chaque tâche enregistre le site et l’instance qui l’ont lancée ; le sous-processus
reçoit explicitement cet identifiant et vérifie son rattachement avant exécution.
Le sélecteur est bloqué pendant une opération. Le serveur refuse aussi le
changement, même si un ancien écran tente de le demander. Les actions de travail
portent l’identifiant du site affiché : si un autre écran a changé de projet entre
temps, elles sont refusées. Une ancienne interface sans cet identifiant doit être
rouverte après la mise à jour.

Les tâches, diagnostics, préparations et paquets de mise à jour du site historique
restent dans `.local/studio`, afin de préserver les traces et messages existants.
Pour les autres sites, ces données sont dans `.local/<instance>/studio`.
WordPress, les reçus de publication, sauvegardes et réglages restent déjà dans le
dossier propre à chaque instance. Les requêtes simultanées du serveur navigateur
utilisent un contexte indépendant par requête ; un changement de sélection ne
redirige pas une tâche déjà lancée vers une autre instance.

La version desktop cible macOS 14 ou ultérieur, nécessaire aux profils WKWebView
persistants séparés. Chaque projet dispose d’une vue WordPress et d’un identifiant de profil WKWebView
persistant distinct. Les autres vues sont masquées pendant l’affichage du site
choisi ; la connexion historique conserve son profil existant. Les identifiants
de profil des nouveaux sites sont déterministes à partir de leur ID. Les
prévisualisations continuent de s’ouvrir dans le navigateur externe.

Pour enregistrer une autre copie déjà installée, munie de son reçu d’import et
de son [site.json](SITE-CONFIGURATION.md) :

```sh
python3 scripts/site_registry.py register --instance starter-mon-site
python3 scripts/site_registry.py list
```

La commande prend uniquement un nom d’instance validé sous `.local` ; aucun chemin
arbitraire n’est accepté. Le premier enregistrement explicite peut concerner un
projet autre que la démonstration. Un ID, une instance, une URL publique, un Worker
ou un bucket déjà enregistré pour le même compte ne peuvent pas être réutilisés
par un autre site. Une configuration ou un registre invalide bloque l’accès plutôt
que de sélectionner silencieusement une destination par défaut.

L’enregistrement ne provisionne aucune ressource distante et ne fabrique pas de
reçu de publication. Les ressources et l’installation du projet doivent être
préparées par leur parcours habituel. L’[interface Ajouter un site](ADDING-SITE.md) importe les paquets initiaux v2
et retrouve une copie déjà installée sans remplacer ses contenus. L’exporteur conserve pour le moment le contrat du starter validé.

Validation : tests Python de registre, doublons, contexte concurrent, tâche
rattachée, ancien écran et paquets ; tests Rust des labels et profils ; parcours
Chrome A → B → A sur deux projets temporaires sans Docker ni Cloudflare, vérifiant
les dates, historiques et le rejet d’une publication issue de l’ancien site.
Les fixtures se lancent avec `python3 tests/multisite-server.py`, puis
`node tests/multisite-browser.mjs <URL locale affichée>`. Les projets de test ne
sont pas ajoutés au registre réel. Capture : `.local/studio/multisite-switch.png`.


Le registre accepte aussi les sites issus d’un [paquet de livraison signé](DELIVERY-PACKAGES.md),
en mode géré sans destination Cloudflare locale. Pour ceux-ci, le reçu vérifié et
l’empreinte de la description sont obligatoires. L’UUID du projet ne peut pas être
enregistré deux fois. La publication et les réglages distants attendent le service
agence ; ils ne réutilisent pas les accès du développeur.
