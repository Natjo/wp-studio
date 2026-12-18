# Livraison agence → client

Évolution de la direction produit : [Git et paquets portables](GIT-AND-PACKAGES.md).
Le projet doit pouvoir être livré depuis son dépôt et une sauvegarde privée ;
le `.wpstudio` devient une variante autonome utilisant le même installateur.
Le parcours par paquet décrit ci-dessous correspond à l’implémentation actuelle.

Statut : parcours cible défini le 17 décembre 2026 ; la [description signée et son import](DELIVERY-PACKAGES.md) sont désormais implémentés. Ce document fixe la suite du
produit ; il ne signifie pas que le mode client, l’authentification ou le service
de publication sont déjà disponibles. L’application actuelle reste l’outil de
développement utilisant la connexion Wrangler de ce poste.

## Décision de produit

Une même application **WP Static Studio** sert tous les clients et tous les sites.
L’agence prépare un **projet et son paquet `.wpstudio`**, pas un exécutable Studio
par client. Le client retrouve les sites auxquels il a accès dans le sélecteur.

La préparation commence dans un outil CLI agence du dépôt WP Static Studio. Forge
pourra ensuite appeler ce même moteur depuis son interface. Aucun changement de
Forge ni dépendance à sa disponibilité n’est nécessaire pour avancer.

| Action | Agence / développeur | Client dans Studio |
| --- | --- | --- |
| Développer thème, ACF et extensions | Oui, dans Forge ou le dépôt | Modifier les contenus et champs prévus |
| Configurer Worker, R2, domaine et DNS | Oui | Consulter l’adresse publique et le statut |
| Définir les réglages techniques d’export et de cache | Oui | Réglages éditoriaux explicitement prévus seulement |
| Préparer et signer un paquet initial ou technique | Oui | Importer ou installer le paquet autorisé |
| Inviter une personne et attribuer ses droits | Oui | Accepter son invitation et se connecter |
| Publier et restaurer une version publique | Oui | Selon ses droits sur ce site |
| Gérer jetons Cloudflare et clés privées de signature | Oui, hors de l’app client | Aucun accès nécessaire |

Le futur espace client ne présente pas la page de réglages Cloudflare actuelle.
L’agence conserve l’accès à cette configuration dans son outil. Cacher un menu ne
constitue cependant pas un contrôle d’autorisation : les opérations distantes
sont autorisées par le serveur.

## Parcours agence

1. Développer et tester le site dans le dépôt existant, avec son runtime local.
2. Créer le projet agence et son identifiant immuable. Rattacher le site WordPress
   et ses paquets à ce même `project_id`, actuellement un UUID dans les paquets.
3. Préparer sa destination Cloudflare dédiée : Worker, bucket et adresse publique.
   Pour la première version, l’agence exploite ces ressources sur son compte ;
   aucun compte Cloudflare n’est requis pour le client. Le domaine personnalisé
   reste une opération agence, indépendante d’une livraison sur `workers.dev`.
4. Effectuer une première publication de référence et la vérifier. La livraison
   ne doit pas obliger le client à créer des ressources ou à réparer un historique
   vide au premier lancement. Le service agence fournit le reçu de référence.
5. Produire un paquet initial `full` signé : thème, extensions autorisées, médias,
   base nettoyée et description portable du projet. Vérifier le paquet avec la clé
   publique de confiance avant de l’exposer à un destinataire.
6. Inviter nominativement le client, avec ses droits sur le projet. Un paquet
   envoyé à quelqu’un ne lui donne pas automatiquement le droit de publier.
7. Livrer le paquet par un téléchargement privé ou un canal de transfert adapté.
   L’invitation, elle, est individuelle, limitée dans le temps et à usage unique.

Aucune clé privée agence, connexion Wrangler, session, mot de passe source ou
licence stockée dans les options WordPress n’entre dans le paquet. Sa signature
prouve son intégrité et son éditeur ; elle ne chiffre pas la base et les médias.
Le paquet et les sauvegardes restent donc des données privées.

## Parcours client

1. Installer l’application Studio commune. La distribution client devra être
   signée et notarisée, indépendante du dossier de développement actuel.
2. Accepter son invitation et se connecter à son compte Studio. Le compte Studio
   et le compte WordPress local sont deux identités distinctes.
3. Cliquer sur **Ajouter un site**, puis choisir un projet autorisé ou importer
   le paquet reçu. Studio vérifie la confiance, la signature, les empreintes,
   la compatibilité et le rattachement au bon projet avant toute installation.
4. Vérifier les prérequis locaux. Le [moteur natif macOS](NATIVE-RUNTIME.md)
   permet WordPress sans Docker sur Apple Silicon, macOS 15 ou ultérieur. Les
   anciennes copies Docker se migrent depuis Studio. La distribution client
   complètement autonome et les autres plateformes restent à finaliser.
5. Créer une copie locale isolée, ses ports, ses identifiants locaux neufs et son
   profil WordPress. Le nom, l’adresse publique et les paramètres du projet sont
   importés automatiquement ; aucun `site.json` à remplir et aucun terminal pour
   le client. Le stockage de distribution devra quitter le dépôt sous Documents
   pour les emplacements de données de l’application.
6. Modifier le contenu dans WordPress, puis prévisualiser dans le navigateur
   externe. L’édition et l’aperçu locaux restent possibles hors connexion après
   installation ; les opérations distantes nécessitent une connexion autorisée.
7. Cliquer sur **Publier mon site**. La modale suit la préparation locale, l’envoi
   et la vérification distante. Le succès et la date ne changent qu’après
   confirmation du serveur. L’historique appartient au projet sélectionné.

La réimportation du même projet propose d’ouvrir sa copie existante. Elle ne
remplace jamais silencieusement une base éditoriale. Les collisions de projet,
d’instance ou de destination sont bloquantes. La première livraison ne crée pas
encore une synchronisation éditoriale entre plusieurs postes.

## Configuration et confiance

Trois informations sont séparées :

- **Configuration agence** : destination Cloudflare complète, ressources,
  réglages de zone, politiques techniques, clés et autorisations. Le `site.json`
  actuel reste utile côté développement ; il ne devient pas un formulaire client.
- **Description portable signée** : identité du projet, nom affiché, origine
  publique attendue et compatibilité. Ni chemin du développeur, ni port local,
  ni instance Docker imposée, ni secret. Elle appartient au manifeste signé du
  paquet initial. Un [exemple de contrat](contracts/client-delivery.example.json)
  décrit les champs acceptés par le paquet initial format 2.
- **Session et droits courants** : obtenus auprès du service agence après
  authentification, stockés et renouvelés via le mécanisme de session de Studio.
  Les droits ne viennent ni d’un booléen local `is_admin`, ni du paquet.

La clé publique de confiance est fournie par l’application ou un catalogue agence
préalablement approuvé. Une clé incluse dans l’archive ne s’approuve jamais elle-même.
Le serveur vérifie que le `project_id` du paquet et celui de l’adhésion de la
personne correspondent. L’ID historique du registre local reste stable : pas de
renommage automatique ni de perte de connexion du site déjà installé.

Le service est identifié par une référence connue de l’application, pas par une
URL arbitraire du paquet à laquelle Studio enverrait ses identifiants. Le serveur
reste la référence pour la destination active et les droits, notamment après un
changement de domaine ou une révocation.

Les métadonnées et le code PHP nécessaires au WordPress local restent lisibles
sur le poste du client. L’objectif est de retirer les commandes techniques de son
parcours et de ne lui remettre aucun secret agence, pas de rendre ses fichiers
locaux invisibles au propriétaire de la machine.

## Publication déléguée

```mermaid
flowchart LR
  A[Outil agence / futur Forge] -->|Configuration et droits| S[API privée Studio]
  A -->|Paquet signé| P[Stockage privé des paquets]
  C[Studio client] -->|Connexion et projet autorisé| S
  P -->|Téléchargement autorisé| C
  C -->|Artefact public audité| S
  S -->|Destination résolue côté serveur| W[Worker et R2 du projet]
```

La version client ne réutilise pas la connexion Wrangler de l’agence. Elle ne
reçoit pas de jeton Cloudflare et n’appelle pas les API de déploiement directement.
Elle utilise une session personnelle du service privé Studio ; les secrets de
déploiement et la clé privée de signature restent côté agence.

Pour chaque publication, le service :

1. Vérifie la session, l’appartenance au projet et le droit de publier.
2. Résout lui-même le compte, le Worker et le bucket depuis le projet enregistré.
   Une destination proposée par le client ou un fichier modifié est refusée.
3. Ouvre un envoi limité au projet, borné en durée, chemins et volume. Accepte les
   seules pages et ressources publiques avec leurs empreintes ; jamais de SQL,
   PHP, secrets, `wrangler.json`, `entry.ts` ou Worker exécutable fourni par le client.
   Le code Worker est un modèle maîtrisé par l’agence.
4. Vérifie les fichiers reçus, réutilise les objets immuables identiques et prépare
   une release sans activer un site incomplet.
5. Verrouille le projet et compare la version active attendue avant activation.
   Si un autre poste a publié, refuse l’écrasement et explique le conflit ; aucune
   fusion automatique de bases WordPress n’est supposée disponible.
6. Déploie, vérifie les pages et ressources, puis confirme le reçu et la date.
   En cas d’échec, restaure et vérifie la version précédente. Une restauration
   non confirmée bloque les nouvelles publications et nécessite l’agence.

Les messages de progression doivent distinguer préparation, envoi, activation et
vérification. Une reprise ne redéploie pas deux fois une demande déjà validée :
les requêtes de publication portent un identifiant d’idempotence. Les journaux
attribuent l’action à une personne et un projet sans enregistrer leurs secrets.

La restauration d’une release publique suit les mêmes contrôles et ne remplace
pas le contenu du WordPress local. Une révocation empêche les opérations distantes
sans effacer la copie locale. Les sauvegardes ne sont jamais publiées.

## Droits et interface

| Droit serveur | Fonction client |
| --- | --- |
| Accès au projet | Retrouver son site et télécharger ses paquets autorisés |
| Édition | Travailler dans la copie WordPress locale |
| Publication | Demander une publication de ce projet |
| Restauration publique | Restaurer une release conservée de ce projet |
| Mise à jour technique | Installer un paquet technique autorisé et signé |
| Administration agence | Configurer les destinations et gérer les membres côté agence |

Le profil client WordPress devra disposer des capacités éditoriales requises par
les pages, menus, médias et CPT du site, sans exposer l’édition du thème, des
extensions ou du schéma ACF. Le prototype crée encore un compte administrateur
local : ce profil éditorial n’est pas encore implémenté. Le contrôle distant ne
repose jamais sur le rôle de ce compte WordPress local.

La page Cloudflare et la génération de paquets restent des fonctions agence.
Côté client, les informations utiles sont le nom du site, son URL, l’état de sa
copie, les versions et les éventuels problèmes de connexion. Il n’y a pas de
bouton client permettant de choisir librement une destination de déploiement.

## État réel et ordre d’implémentation

| Élément | État actuel |
| --- | --- |
| Paquet initial signé, base nettoyée, import CLI isolé | Implémenté, pour le starter validé |
| Paquet technique signé, sauvegarde et mise à jour locale | Implémenté |
| Configuration locale, registre, sélecteur et profils par site | Implémenté |
| Export audité, R2 différentiel, vérification et rollback | Implémenté en mode développeur avec Wrangler |
| Configuration de livraison portable dans le paquet | Implémentée en format 2, import et configuration locale gérée ; format 1 conservé |
| Écran Ajouter un site et installation guidée | Implémenté pour les paquets v2 ; confiance et runtime du prototype |
| Service agence, membres, sessions et invitations | À implémenter |
| Publication client sans secret Cloudflare | À implémenter, dépend du service agence |
| Profil éditorial WordPress client | À implémenter |
| Application client distribuable, Keychain, signature/notarisation | À implémenter |
| Intégration de la préparation dans Forge | Différée |

La description portable est maintenant incluse dans le paquet initial format 2,
vérifiée et transformée en configuration locale à l’import. Les anciens paquets
restent compatibles avec leur parcours de développement ; ils n’acquièrent pas
implicitement de droits ou de destination client.

L’[ajout de site dans l’interface](ADDING-SITE.md) vérifie désormais l’identité
signée, demande confirmation et ouvre un projet déjà installé sans réimport.

Ensuite : ajouter le service privé et ses autorisations, raccorder une publication
client de bout en bout sur un deuxième projet isolé, puis préparer la distribution.
L’authentification et l’autorisation sont des prérequis de la livraison client,
même si la synchronisation éditoriale et la collaboration restent ultérieures.
Aucun « mode client sécurisé » n’est annoncé sur la seule base de menus masqués.

Critères de sortie : installation propre sans outils de développement ni compte
Cloudflare du client, configuration automatique, absence de secrets agence,
refus d’une autre identité/projet/destination, révocation effective, reprise et
rollback vérifiés, et fonctionnement conservé du site existant. Docker reste un
prérequis tant qu’un autre runtime n’a pas été livré.
