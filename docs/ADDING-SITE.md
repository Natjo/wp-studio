# Ajouter un site dans Studio

L’entrée **Ajouter un site**, à la fin du menu des sites, ouvre une fenêtre de vérification
et d’installation. Il est également disponible lorsqu’aucun site n’est installé.
Il importe un paquet initial `.wpstudio` au format 2, signé par une clé de
confiance déjà approuvée sur ce poste. Il ne crée pas un site vierge ni de
ressources Cloudflare.

## Parcours

1. Ouvrir le menu des sites et choisir **Ajouter un site**, puis **Choisir un paquet**.
2. Studio copie le fichier dans son stockage privé et vérifie signature,
   intégrité, format, identité et compatibilité. Aucun conteneur n’est démarré
   avant cette vérification et la confirmation de l’utilisateur.
3. Vérifier le nom, l’adresse publique et les versions WordPress/PHP affichés.
   Pour une nouvelle copie, le [moteur natif](NATIVE-RUNTIME.md) est utilisé s’il
   est installé et compatible. Sur les copies Docker historiques, Docker Desktop et Docker Compose doivent être
   disponibles ; une indication bloque l’installation si ce n’est pas le cas.
4. Cliquer sur **Installer le site**. La progression suit la vérification,
   l’installation de WordPress, la restauration et l’enregistrement.
5. Après réussite, le site est ajouté au sélecteur, sélectionné et WordPress
   devient disponible dans l’application. Les nouvelles copies livrées restent
   en mode géré, sans publication directe tant que le service agence n’est pas
   raccordé.

**Annuler** ferme le résumé et supprime la copie de paquet mise en attente.
L’installation commencée ne se ferme pas par Échap ; elle continue dans son
processus de travail si l’interface est fermée. Au retour, Studio retrouve sa
progression ou signale une interruption. Une interruption ne déclenche jamais
le remplacement automatique d’une copie partielle.

## Site déjà présent

La recherche repose sur l’UUID du projet et la confiance de signature, et non
sur le seul nom du fichier. Si le projet est déjà installé, Studio propose
**Ouvrir le site**. Le paquet est revérifié, puis la copie existante est
sélectionnée sans réimporter la base, remplacer la configuration ou réinstaller
le code. Une copie valide non encore enregistrée peut être enregistrée à cette
occasion. Un projet existant dont la configuration doit être rétablie n’est pas
écrasé.

Ouvrir une copie déjà installée ne nécessite pas de restauration ni de nouveau
Docker ; si ses services sont arrêtés, le bouton de démarrage habituel reste
 disponible. L’import d’un paquet technique utilise toujours **Installer une
évolution du site** : les deux parcours sont distincts. Les anciens paquets
initiaux sans description de livraison restent utilisables via les outils
 développeur, sans configuration cliente implicite.

## Isolation et contrôles

- Sélecteur natif uniquement depuis la WebView principale de Studio ; aucun
  chemin fourni par le frontend. Celui-ci reçoit un jeton opaque de sélection.
- Upload de développement navigateur limité à 700 Mo, loopback, origine et session
  CSRF, avec les mêmes contrôles de paquet que l’application native.
- Clé publique de confiance fixée côté moteur. L’archive ne peut pas approuver
  sa propre clé ni remplacer le trousseau de confiance.
- Paquet revérifié après confirmation, empreinte de la copie privée comparée au
  résumé, puis contrôles d’import du format 2 avant création du runtime.
- Une opération active empêche une installation concurrente. Pendant
  l’installation, publication, changement de site et autres tâches sont bloqués
  aussi côté serveur.
- Copie locale existante ou collision : aucun écrasement. Une erreur conserve
  les autres sites et peut laisser une copie isolée pour diagnostic.
- Aucune publication, invitation ou configuration distante pendant l’import.

Les paquets en attente sont dans `.local/studio/site-inbox/`. Les tâches et leurs
logs privés sont dans `.local/studio/site-install-jobs/`, avec un pointeur
`site-install-job.json` pour la reprise de l’affichage. Les chemins, tokens et
payloads de travail ne sont pas exposés dans le statut public du job. Les paquets
utilisés avec succès sont supprimés de la boîte d’attente ; en cas d’échec, ils
peuvent rester disponibles pour le diagnostic. Ce stockage reste celui du
prototype développeur ; la distribution autonome et le trousseau de confiance
client de production restent des étapes séparées.

## Validation

- Tests Python : contrôle sans démarrage, annulation, signatures et format,
  modification après résumé, nouvelle installation, réouverture, Docker absent,
  échec, verrou et conservation d’une copie apparue pendant une course.
- Chrome : résumé réel d’un paquet signé, annulation, nouvelle sélection puis
  ouverture du projet existant ; contenu, configuration et historique inchangés.
- Test Docker réel dans un registre temporaire : installation et sélection d’un
  nouveau site, WordPress actif, mode géré sans publication, ancien contenu
  conservé ; conteneurs et volumes de test supprimés ensuite.

```sh
node tests/site-import-browser.mjs <URL locale> --package=/chemin/livraison.wpstudio
python3 tests/site-import-cycle.py --package /chemin/livraison.wpstudio
```

Le premier test suppose que le projet du paquet est déjà installé. Le second
utilise des répertoires, un registre et un nom de projet Docker temporaires et ne
touche pas au registre réel. Preuve : `.local/site-import-job-verification.json`.
Capture du résumé : `.local/studio/add-site-review.png`.
