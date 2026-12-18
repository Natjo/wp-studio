# Export statique de la fixture

Ce deuxième jalon de phase 0 utilise WordPress pour rendre le site, puis produit
des fichiers consultables sans PHP ni MariaDB. Il couvre uniquement la fixture
locale Studio. Aucune modification de Forge ni opération sur Cloudflare.

## Construire et consulter

Depuis la racine du dépôt, avec la fixture démarrée :

```sh
python3 scripts/static_build.py build
python3 scripts/static_build.py audit
python3 scripts/static_build.py serve --port 8788
```

L'aperçu est accessible sur <http://127.0.0.1:8788/> ; Ctrl+C arrête le serveur
si la commande a été lancée dans ton terminal. Il sert exclusivement les fichiers
de la release choisie à son démarrage et ne contacte jamais WordPress. Pour
consulter une nouvelle release, relancer le serveur.

`--instance autre-demo` sélectionne une autre fixture. Le domaine cible des
canoniques et du sitemap est `https://studio-demo.example`, domaine de
démonstration réservé, pas une adresse déployée. Pour préparer un autre domaine :

```sh
python3 scripts/static_build.py build --public-origin https://exemple.fr
```

Ce paramètre ne crée aucune ressource distante. Navigation et ressources restent
en chemins relatifs à la racine pour fonctionner aussi dans l'aperçu local.
La fixture étant privée pour les moteurs de recherche, le build conserve
`noindex` et génère un `robots.txt` avec `Disallow: /`.

## Résultat observé

Le 15 décembre 2026, sur la fixture inchangée :

- 13 routes : accueil, à propos, cinq actualités, trois pages d'archive et trois
  pages de thématiques avec leur pagination.
- 21 fichiers publics, totalisant 282 992 octets : pages, page 404, sitemap,
  robots.txt, CSS WordPress/thème, script de pagination et images responsives.
- Deux builds successifs avec les mêmes sources ont donné la même release.
- Les pages et ressources ont été vérifiées avec WordPress **et** MariaDB arrêtés.
- Dans Chrome : chargement HTML de 2 à 4 puis 5 actualités, sans doublon,
  exception JavaScript, ressource manquante, cookie applicatif ou appel backend/tiers.
- Après le test, les services initialement démarrés ont été relancés.

Ce total est un poids de fichiers, pas une mesure de transfert réseau compressé
ou un benchmark de performance. Le comportement d'hébergement Cloudflare reste
à tester, notamment redirections et statuts HTTP.

## Contrôle du build

L'inventaire est produit par `prototype/wordpress/inventory.php`, exécuté
uniquement via WP-CLI. Il sélectionne les pages et actualités publiées, refuse
les contenus protégés par mot de passe, et déduit les archives à partir des
thématiques et de la pagination de la fixture.

Le profil de rendu `X-Studio-Static: fixture-v1` retire les liens techniques
WordPress et scripts emoji/spéculation de ces seules requêtes. Le PHP et les
cards du thème continuent à produire le contenu. Aucun changement de la preview
WordPress normale. La page 404 est rendue via une vraie réponse WordPress 404.

L'exporteur réécrit les URLs de navigation, `src`, `srcset` et les références
`url()` CSS. Il télécharge uniquement les ressources référencées et autorisées,
vérifie leurs statuts HTTP et types MIME, et refuse les redirections ou cookies
inattendus. Il ne copie jamais un dossier WordPress ou uploads en totalité.

Chaque fichier possède une taille et un SHA-256. Les fichiers sont préparés dans
un dossier temporaire puis audités avant activation de la release immuable :

```text
.local/demo/
  static-current                 # Identifiant de release active
  static-test-report.json         # Résultat du test sans backend
  releases/static-…/
    manifest.json                # Routes, ressources, révisions et hashes
    audit.json                   # Résultat de l'audit de build
    public/                      # Seul dossier destiné à l'hébergement
      index.html
      404.html
      sitemap.xml
      robots.txt
      actualites/…
      thematique/…
      wp-content/…
      wp-includes/…
```

Un échec de génération ou d'audit n'active pas le nouveau build. Les anciennes
releases sont conservées. Les manifestes et rapports restent hors du dossier
public ; le serveur d'aperçu ne les expose pas.

L'audit bloque les fichiers supplémentaires ou manquants, liens symboliques,
hashes incorrects, ressources ou routes absentes, marqueurs privés de la fixture,
secrets locaux connus, URLs locales et dépendances PHP/API non exportées. Les
formulaires, iframes, scripts et handlers inline ainsi que les URLs externes sont
refusés dans ce prototype. Un refus identifie une incompatibilité à traiter,
plutôt que de laisser un lien cassé dans le build.

## Vérifier automatiquement

```sh
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 scripts/static_build.py verify-offline
```

Neuf tests indépendants de Docker vérifient les refus : traversée de chemins,
URLs dynamiques ou externes, PHP, contenus privés, secrets, fichiers ajoutés ou
altérés, liens symboliques et ressources manquantes, ainsi que la réécriture
des images responsives et dépendances CSS.

`verify-offline` utilise Docker, Node 22+ et Chrome. Il arrête uniquement les
deux services de l'instance sélectionnée, confirme que le port WordPress ne
répond plus, démarre un serveur statique temporaire et vérifie toutes les pages
et ressources ainsi que le bouton dans Chrome. Il teste les vraies réponses
404, dont `/wp-admin/`, `/wp-json/`, `.env` et les requêtes de recherche.
Les services initialement démarrés sont relancés dans un bloc de restauration,
y compris après une erreur normale. Une interruption forcée peut nécessiter
`python3 scripts/prototype.py up` pour les relancer manuellement.

## Limites de ce jalon

- Inventaire limité aux routes de la fixture, sans découverte générale de plugins,
  redirections, langues, routes personnalisées ou combinaisons de filtres.
- Aucun endpoint REST exporté ou simulé. Le futur Worker/D1 fournira cette partie.
- Aucun import `.wpstudio`, export de données éditoriales ou synchronisation.
- Pas de minification, conversion d'images, hash dans les URLs des ressources,
  cache longue durée ou publication. L'aperçu répond avec `Cache-Control: no-store`.
- Parseur HTML/CSS volontairement strict : pas de scripts inline, SVG autonomes,
  imports CSS entre guillemets, imports JavaScript dynamiques ou graphe général
  de dépendances. Les seuls scripts de la fixture sont connus et testés.
- L'inventaire calcule une empreinte des données avant et après le rendu, et le
  build contrôle aussi les sources techniques. Il refuse les changements détectés
  pendant l'export, mais ne verrouille pas les écritures WordPress : ne pas éditer
  pendant le build. Une capture atomique multi-utilisateurs reste à développer.
- Les contrôles de fuite portent sur la fixture, ses secrets et ses formats
  autorisés. Ce n'est pas un audit universel des données de tous les plugins.

La [preuve de concept Cloudflare](../cloud/README.md) sert désormais ces fichiers
et reproduit l'endpoint REST paginé avec D1. Le [cycle de release et rollback](../cloud/MEDIA-RELEASES.md)
est validé à distance avec Static Assets, D1 et R2, avec WordPress/MariaDB arrêtés.
