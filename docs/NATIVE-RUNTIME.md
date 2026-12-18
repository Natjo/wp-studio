# WordPress local sans Docker

Le moteur natif macOS exécute WordPress, PHP, MariaDB et WP-CLI depuis des
binaires privés à Studio. Il ne lance ni Homebrew, ni service système, ni Docker
pour les sites natifs. Les anciennes copies Docker restent identifiées comme
telles jusqu’à leur migration explicite.

## Versions et plateforme

Le premier ensemble est destiné à **macOS Apple Silicon, macOS 15 ou ultérieur**.
WordPress 6.8.3, PHP 8.3.37 et MariaDB 11.4.14 conservent les branches utilisées
par le starter. ACF et les plugins proviennent du paquet signé du site.
Intel, Windows et les anciennes versions de macOS nécessitent d’autres binaires
et des essais dédiés ; leur prise en charge n’est pas déclarée.

Les archives et bibliothèques sont épinglées par SHA-256 dans
[`runtime/native-lock.json`](../runtime/native-lock.json). PHP vient de StaticPHP,
MariaDB, PCRE2 et OpenSSL des archives Homebrew ; WordPress et WP-CLI de leurs
sources officielles. Homebrew n’est pas installé sur le poste client. Le script
réécrit les dépendances Mach-O vers `@loader_path`, refuse les dépendances non
verrouillées, signe les exécutables localement et contrôle les extensions PHP.
Le bundle final contient son index de fichiers et des références aux licences
et sources. Une distribution commerciale nécessite encore la préparation
complète des notices, sources et obligations de chaque composant, puis une
signature et une notarisation de l’application.

## Préparer le moteur sur le poste de développement

```sh
python3 scripts/native_bundle.py
python3 scripts/studio_desktop.py --build-only --offline
```

Les téléchargements sont conservés dans `.local/native-downloads/` ; `--offline`
réutilise uniquement les archives dont le hash est correct. Le bundle assemblé
est `.local/native-engine/`, puis copié dans
`WP Static Studio.app/Contents/Resources/engine/`. Sa taille est d’environ 213 Mo.
Les processus lancés par l’application utilisent cette ressource fixe. La CLI
utilise le bundle du workspace. `--replace-stopped` permet une reconstruction
locale du moteur après arrêt des copies natives ; une mise à jour distante du
moteur n’est pas implémentée.

L’application de développement utilise toujours les scripts Python et les
outils d’export du workspace. La présence de PHP/MariaDB dans l’app ne signifie
pas que l’ensemble de la distribution client est déjà autonome.

## Ajouter un site

Lorsque le moteur compatible est installé, **Ajouter un site** utilise le
moteur natif pour les nouvelles installations. Le paquet `.wpstudio` ne choisit
aucun exécutable ni chemin local. La vérification de signature et d’intégrité,
le refus d’écraser une copie existante et le contrôle de la révision restaurée
restent obligatoires. Les paquets actuels restent compatibles : leur Compose
historique est vérifié mais n’est pas exécuté par le moteur natif.

Import CLI explicite :

```sh
python3 scripts/studio_package.py import --engine native \
  --instance starter-client --package .local/packages/ID.wpstudio
```

La préférence locale agence `.local/studio/runtime.json`, si présente, permet
d’imposer `{"format":1,"engine":"docker"}` ou `native`. Elle ne vient jamais
du paquet client. Sans préférence, un moteur natif disponible est privilégié.

## Migrer une copie Docker existante

Dans la sidebar : **Utiliser WordPress sans Docker**. Le résumé demande
d’enregistrer les saisies WordPress avant de continuer. Studio :

1. Arrête les écritures HTTP et sauvegarde la base complète, les contenus et
   médias. Les empreintes des contenus et comptes sont conservées.
2. Teste le site sur une copie native temporaire, avec ses propres processus.
3. Active le moteur natif à la même adresse et vérifie à nouveau les comptes,
   contenus, pages et écran de connexion.
4. Confirme la migration et arrête l’ancienne base Docker du site.

Le registre, les destinations, réglages et historiques de publication restent
sur place. Les données Docker et la sauvegarde privée ne sont pas supprimées.
Aucun déploiement Cloudflare n’est effectué. Les secrets de connexion locaux
restent propres au site. Les nouvelles clés WordPress peuvent nécessiter une
nouvelle connexion dans l’administration.

Les sauvegardes et le journal sont dans
`.local/INSTANCE/runtime-migration/`. Un échec rétablit la copie précédente ; une
interruption laisse **Rétablir WordPress** disponible. Les autres actions qui
écrivent sont bloquées tant que la migration n’est pas rétablie. Le retour à
Docker après de nouvelles saisies natives n’est pas un simple changement de
badge : il nécessiterait de retransférer la base courante. Il n’est pas proposé
comme bascule permanente.

## Isolation et services

Chaque instance possède son répertoire MariaDB, sessions et fichiers temporaires
privés, son port HTTP loopback et son socket SQL dans un répertoire privé à
chemin court. MariaDB utilise `--skip-networking`, sans port TCP. Le serveur PHP
écoute sur `127.0.0.1`, avec quatre workers pour le rendu parallèle local.
Le routeur bloque les fichiers privés et l’exécution PHP dans les uploads.
Les processus sont identifiés par PID, heure de démarrage et commande complète ;
Studio ne termine pas un PID réutilisé par un autre programme.

Les fichiers PHP s’exécutent sous le compte macOS de l’utilisateur : les paquets
techniques doivent rester signés et approuvés. Le moteur natif n’apporte pas
l’isolation par conteneur de Docker. Il s’agit du WordPress local, jamais d’un
serveur public. Les commandes démarrer/arrêter, sauvegarde SQL, export et
précontrôle des évolutions sont raccordées au moteur sélectionné par instance.

## Vérification reproductible

```sh
python3 -m unittest discover -s tests -p 'test_*.py'
python3 tests/native-runtime-cycle.py --package .local/packages/ID.wpstudio
python3 tests/native-migration-cycle.py --package .local/packages/ID.wpstudio
```

Le premier cycle vérifie un import signé, les versions, ACF, le navigateur,
l’export statique, le Worker local, le refus des fichiers privés, le redémarrage
et la restauration SQL. Le second crée une copie Docker temporaire, injecte un
échec d’activation, vérifie le rétablissement puis la migration réussie et une
édition native persistante sans commande Docker. Les essais ne déploient rien
et ne modifient pas le site ni le registre réels.

Les cycles local et de migration ont été exécutés avec succès, y compris
l’échec d’activation volontaire et son rétablissement. Les résultats sont
`.local/native-engine-verification.json` et `.local/native-migration-verification.json`.
Une nouvelle installation depuis les exécutables dans les ressources de l’app
a également été vérifiée, avec chemins contenant des espaces et aucun appel
Docker/Homebrew : `.local/native-app-engine-verification.json`.
La connexion à WordPress et l’ouverture de l’éditeur ACF ont été contrôlées
en navigateur, sans sauvegarde éditoriale : `.local/native-admin-verification.json`. Le test interface
`tests/native-migration-browser.mjs URL` vérifie le résumé et la progression avec
une action interceptée, sans migrer le site réel.
