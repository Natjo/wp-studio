# Starter Lonsdale : transport local vérifié

Prototype CLI indépendant de Forge et du dépôt original du starter.
Le code est copié depuis l'objet Git `8710d3561acef116ef8236d343e9607e8dc266dc`
de `Natjo/starterkit-lonsdale-2027`, sans reprendre ses modifications locales.
Les 187 fichiers compilés sont contrôlés par le validateur Rspack du starter.

Le runtime épinglé utilise WordPress 6.8.3, PHP 8.3 et MariaDB 11.4.
Le thème et ses dépendances compilées, ACF Pro, Classic Editor, wp-static et
wp-webp sont inclus. Les autres plugins du starter ne sont pas activés.
ACF Pro conserve ses conditions de licence ; aucune activation de licence n'est exportée.

## Utilisation

Depuis la racine du projet, avec Docker disponible :

```sh
python3 scripts/starter.py up --instance starter-demo
python3 scripts/studio_package.py export --instance starter-demo
python3 scripts/studio_package.py verify --package .local/packages/ID.wpstudio
python3 scripts/studio_package.py import --instance starter-client --package .local/packages/ID.wpstudio
python3 scripts/starter.py generate --instance starter-client
```

Remplacer `ID` par l'identifiant annoncé par l'export. Le nom de destination
ne doit pas déjà exister. Une instance existante n'est jamais écrasée.
L'URL et le chemin du mot de passe sont annoncés lors de l'installation.
L'utilisateur local est `studio`. Les secrets restent dans `.local/NOM/`,
avec des permissions restreintes ; ils ne sont jamais ajoutés au paquet.

La clé publique de confiance par défaut est
`.local/package-keys/agency-test.public.pem`. Pour transporter un paquet vers
un autre poste, transmettre cette clé par un canal de confiance puis utiliser
`--trusted-key CHEMIN`. La clé privée ne doit pas accompagner le paquet.
Ces clés locales de test devront être remplacées par une gestion des éditeurs
et une politique de rotation dans l'application finale.

## Contrat et vérifications

Le paquet contient le thème, les quatre plugins, les médias, une base SQL
nettoyée, la configuration, le modèle Compose approuvé, un manifeste SHA-256
et sa signature RSA. L'import vérifie la signature avec une clé déjà approuvée,
les hashes et tailles, les chemins et les versions avant de lancer Docker.
Les archives modifiées, chemins ambigus, liens symboliques et fichiers non
déclarés sont refusés. Le Compose reçu est comparé au modèle intégré ;
le runtime exécuté est toujours celui de Studio.

L'export suspend brièvement le serveur WordPress source, clone la base dans
une instance temporaire puis nettoie cette copie. Il retire comptes, mots de
passe, sessions, commentaires et options hors liste. Les rôles WordPress et
le type de contenu HTML sont conservés. Les tables ajoutées par d'autres
plugins et les configurations non prévues ne sont pas prises en charge.
Les comptes source et le contenu éditorial sont contrôlés après capture.
Le serveur source est redémarré et la copie temporaire supprimée.

L'import conserve les UUID, identifiants WordPress, relations ACF, taxonomies,
menus et fichiers médias ; il remplace les URLs avec prise en charge des
valeurs sérialisées. Il crée un nouvel administrateur, de nouveaux mots de
passe et de nouveaux sels. La révision normalisée du contenu doit être
identique à celle du manifeste. Une erreur laisse l'instance arrêtée pour
diagnostic, sans remplacer une installation existante.

La fixture comprend trois pages, cinq actualités publiées, un brouillon,
un contenu privé, deux catégories, un menu et une image avec ses variantes.
Les tests dans Chrome vérifient le rendu, l'accordéon, les ressources et
l'absence de requêtes externes. L'édition d'un titre ACF dans la copie a été
vérifiée puis annulée, sans modifier la révision source.

```sh
python3 -m unittest discover -s tests -p 'test_*.py'
node tests/starter-browser.mjs http://127.0.0.1:8890
```

## Génération et suite Cloudflare

`generate` appelle le générateur du plugin wp-static livré avec le starter.
L'adaptateur CLI configure temporairement l'hôte interne Docker `wordpress`
et conserve le port public dans l'en-tête Host. Il ne modifie pas le plugin.
Le HTML est écrit dans le `wp-content/static-pages` de l'instance choisie.

L'[adaptateur Cloudflare du starter](../../cloud/STARTER.md) complète cet inventaire
avec les pages du hub, audite les dépendances, retire la localisation admin-ajax
inutilisée et calcule une CSP sur le HTML final. Il fournit la recherche publique
et sert depuis R2 uniquement les médias référencés par les pages publiques.
Le site dédié est https://wpstudio-starter-4c8ef29e.natjo.workers.dev/.
L'exporteur strict de la première fixture reste distinct.

Aucun paquet `.wpstudio`, code PHP, SQL, plugin sous licence ou secret n'est
publié sur le bucket de médias public. La distribution privée, la synchronisation
multi-utilisateur, les mises à jour différentielles et l'interface desktop
restent à construire.

## Résultat du 16 décembre 2026

- Source locale : http://127.0.0.1:8890/.
- Import final validé : http://127.0.0.1:65461/ (`starter-validated`).
- Administration : http://127.0.0.1:65461/wp-admin/ ; compte `studio`,
  secret dans `.local/starter-validated/admin-password`.
- Paquet validé : `.local/packages/f3bf2f82-d70e-4560-914a-26adbc179e3d.wpstudio`.
- Génération locale : 12 pages, 0 échec ; exhaustive uniquement pour les routes
  collectées par wp-static, pas une garantie sur toutes les routes du thème.
- 43 tests Python réussis après ajout du cycle de publication et rollback ; tests Chrome
  réussis sur la source, les imports et le site public.
- Reçus : `.local/starter-demo/last-package.json` et
  `.local/starter-validated/import-receipt.json`.

Les premiers paquets d'essai ne sont pas la référence ; utiliser celui indiqué
ci-dessus. Le dépôt original conserve ses cinq modifications préexistantes
d'assets compilés ; Forge et son application n'ont pas été modifiés.
