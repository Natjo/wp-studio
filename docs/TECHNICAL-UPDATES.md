# Mises à jour techniques du starter

Le moteur local est disponible dans `scripts/technical_update.py` et depuis
le bouton **Installer une évolution du site** dans la sidebar de Studio.
Il s’agit d’une évolution du thème, des fonctionnalités, des champs ACF ou des
plugins du site préparée par l’agence. Ce bouton ne met pas à jour l’application
Studio elle-même. L’installation autonome et la livraison distante des paquets
ne sont pas incluses dans cette étape.

## Depuis l’application

1. Démarrer la copie WordPress locale et enregistrer les modifications en cours.
2. Cliquer sur **Installer une évolution du site** et sélectionner le paquet
   `.wpstudio` fourni par l’agence dans le sélecteur macOS.
3. Studio vérifie le paquet et affiche sa version et le nombre de fichiers
   modifiés/supprimés. **Annuler** ferme ce résumé sans installer.
4. Cliquer sur **Installer** pour lancer la sauvegarde et les contrôles décrits
   ci-dessous. La progression reste dans la sidebar.
5. Après réussite, WordPress est rechargé. Prévisualiser dans le navigateur,
   puis publier avec le bouton habituel lorsque le résultat convient.

**Revenir au code précédent** apparaît lorsqu’une sauvegarde technique est
disponible. Ce retour conserve les saisies récentes et ne change pas le site
en ligne. **Rétablir l’installation interrompue** apparaît si le journal nécessite
une récupération ; les autres opérations sont alors suspendues.

Le sélecteur natif est accessible uniquement à la vue principale de Studio.
WordPress ne reçoit aucun accès à la commande. Le chemin du fichier ne transite
pas dans le frontend : une copie privée est contrôlée dans
`.local/studio/technical-inbox/`, puis désignée par un identifiant opaque.
Les paquets sélectionnés restent dans ce dossier local, y compris après
annulation. La version navigateur de développement accepte le même fichier
via une route binaire limitée en taille, protégée par origine et jeton de session.

## Deux opérations distinctes

- L’import initial reçoit un paquet `full` avec le site et sa base nettoyée.
- Une évolution reçoit un paquet `technical` signé, avec le code du thème,
  ses dépendances et les quatre plugins du starter. Il ne contient aucune base,
  aucun média, aucun compte, aucun `wp-config.php` et aucun MU-plugin Studio.

Les champs ACF JSON et les assets compilés font partie du code du thème.
Le paquet contient l’ensemble des fichiers des cinq dossiers techniques gérés,
y compris les suppressions de fichiers par remplacement de ces dossiers.
Il ne s’agit pas encore d’un transfert différentiel.

Le projet, l’éditeur approuvé à l’import, la signature, les SHA-256 et la révision
technique de départ sont vérifiés avant toute modification. Un autre projet,
un paquet initial utilisé comme mise à jour ou du code local modifié entraînent
un refus. Une deuxième évolution se construit à partir du dernier paquet
technique, pour conserver cette chaîne de versions.

## Installation locale

1. Verrou commun avec la publication et arrêt temporaire du WordPress cible.
2. Sauvegarde privée de la base complète et de `wp-content`, avec empreintes.
3. Création d’un WordPress jetable avec les données actuelles et le nouveau code.
4. Vérification du rapport éditorial, puis rendu de chaque page et actualité
   publiée. Nouveau contrôle des données après rendu.
5. Remplacement du code cible, contrôle des contenus, médias et comptes,
   redémarrage et vérification HTTP locale.
6. Conservation d’un reçu et de la sauvegarde. Aucun appel de publication
   Cloudflare : le client prévisualise puis utilise **Publier mon site**.

Un échec après le remplacement entraîne la restauration de la sauvegarde prise
au début de cette opération. Un journal persistant permet une récupération
après interruption du processus. La construction et la publication d’une release
sont bloquées tant que cette récupération n’est pas terminée.

## Retour à l’ancien code

`rollback` réinstalle le code précédant la dernière opération **sur les données
actuelles**. Les contenus saisis, médias ajoutés et comptes créés après la mise à
jour sont donc conservés. Une nouvelle sauvegarde et un nouveau contrôle sur
copie isolée précèdent aussi ce retour. Si l’ancien code ne fonctionne plus avec
ces données, le retour est refusé.

`recover` a une autre fonction : terminer la restauration d’une opération
interrompue à partir de son journal et de sa sauvegarde. Ne pas importer
manuellement une ancienne base pour annuler une évolution technique.

## Commandes agence et diagnostic

Depuis la racine du dépôt, avec des chemins explicites :

```bash
# Produire un paquet depuis un wp-content préparé par l’agence.
python3 scripts/technical_update.py export \
  --base-package /chemin/version-precedente.wpstudio \
  --source-content /chemin/nouveau/wp-content \
  --version 1.1.0

# Vérifier la compatibilité sans modifier WordPress.
python3 scripts/technical_update.py inspect \
  --instance starter-exemple --package /chemin/evolution.wpstudio

# Installer uniquement dans cette copie locale.
python3 scripts/technical_update.py apply \
  --instance starter-exemple --package /chemin/evolution.wpstudio

python3 scripts/technical_update.py status --instance starter-exemple
python3 scripts/technical_update.py rollback --instance starter-exemple
python3 scripts/technical_update.py recover --instance starter-exemple
```

La clé de développement locale reste celle de l’import signé du prototype,
sous `.local/package-keys`. `--trusted-key` permet de désigner explicitement la
clé publique à la vérification ; aucune clé embarquée dans un paquet ne devient
automatiquement approuvée. La gestion des clés et leur distribution en production
restent à construire.

Les sauvegardes, journaux et reçus restent sous
`.local/<instance>/technical-updates/`. Ils ne sont jamais envoyés dans le bucket
public. Ils incluent des données privées ; aucune purge automatique n’est encore
appliquée. Les clones `starter-check-*` et leurs volumes Docker sont supprimés
après chaque contrôle normal. Après un arrêt brutal de l’hôte, un clone orphelin
peut nécessiter un nettoyage séparé.

## Périmètre validé

Cette première version vise le starter Lonsdale épinglé, son thème et ses quatre
plugins, avec WordPress 6.8.3 et PHP 8.3. Les migrations explicites de données,
les mises à jour de WordPress/PHP/MariaDB et les autres architectures de sites
ne sont pas prises en charge. La politique `preserve-editorial-v1` contrôle le
rapport éditorial du prototype et les comptes ; elle ne constitue pas un audit
universel de toutes les tables et options de plugins possibles.

Une évolution qui supprime ou transforme des données demande un contrat de
migration distinct. Une modification de structure ACF doit garder les clés des
champs existants quand leurs valeurs doivent rester accessibles. Les essais
actuels couvrent l’ajout d’un champ sans changement de ces clés.

Les opérations se font sur la copie locale pendant une maintenance exclusive :
ne pas éditer le site dans un autre outil pendant l’installation.

## Vérification

Tests automatisés de signature, exclusions de fichiers, projet/éditeur,
incompatibilités, sauvegarde altérée, récupération et blocage de publication :

```bash
python3 -m unittest discover -s tests -p 'test_*.py'
```

Le cycle Docker a été exécuté sur `starter-updates-test`, import indépendant
du paquet initial. Une version modifie le PHP du thème et ajoute un champ ACF.
Après installation, une nouvelle saisie éditoriale précède le retour au code
initial. La révision éditoriale, les médias et les comptes sont contrôlés.
Preuve locale : `.local/technical-demo/verification.json`.

Les scénarios de panne ont leur propre script, limité aux instances nommées
`starter-updates-*`, et nécessitent une copie de test contenant le code de base :

```bash
python3 tests/technical-update-failures.py \
  --instance starter-updates-test \
  --base-package /chemin/initial.wpstudio \
  --valid-update /chemin/evolution.wpstudio
```

Il produit `technical-updates/failure-verification.json` dans cette copie de test.
La copie de travail `starter-validated`, Forge et le dépôt source du starter ne
participent pas à ces essais.
