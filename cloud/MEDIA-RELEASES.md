# Médias R2 et cycle de releases

État au 16 décembre 2026 : R2 est activé par l'utilisateur et le cycle distant
complet Static Assets + D1 + R2 est validé. Le bucket dédié
`wpstudio-demo-4c8ef29e-media` utilise le stockage Standard ; son accès direct
R2.dev est désactivé. Les images sont servies par le Worker.

Le cycle distant publication A → publication B → rollback A a été vérifié avec
deux variantes de titre et d'images. Le site reste sur la version A restaurée :
<https://wpstudio-demo-4c8ef29e.natjo.workers.dev/>.

## Fonctionnement des médias

En mode R2, les images publiques de la fixture quittent le dossier Static Assets.
Leurs fichiers sont préparés séparément et référencés par des URL :

```text
/media/<SHA-256 du contenu>.png
```

Le Worker lit uniquement ces chemins d'images dans le binding `PUBLIC_MEDIA`.
Le bucket doit être dédié aux médias publics ; il ne doit contenir ni packages
techniques ni sauvegardes. Aucun accès public R2.dev ou domaine supplémentaire
n'est nécessaire pour ce test : le Worker sert les images sous le domaine du site.

Les réponses définissent Content-Type, nosniff, ETag et
`Cache-Control: public, max-age=31536000, immutable`. Le cache Workers ne concerne
que ces images publiques, dont l'URL change avec le contenu. Les requêtes HEAD et
If-None-Match sont prises en charge ; les paramètres d'URL, autres méthodes,
fichiers non autorisés et objets absents sont refusés. Aucun cookie n'est transmis
à R2 ni émis par cette route. Les plages Range et les SVG ne sont pas couverts.

L'audit vérifie aussi les médias externes : inventaire exact, fichiers présents,
hash dans le nom et le manifeste, tailles, type déclaré et signature PNG de la
fixture. Un média manquant ou altéré bloque la release. Le répertoire `media/`
reste hors de `public/` et n'est jamais téléversé dans Static Assets.

```text
.local/demo/cloud/releases/cf-…/
  public/                   # HTML/CSS/JS uniquement en mode R2
  media/<hash>.png          # Images à transférer vers R2
  public-manifest.json      # Graph complet, y compris médias externes
  projection.json
  projection.sql
  release.json
```

## Variantes reproductibles

```sh
npm run cloud:prepare -- --public-origin https://wpstudio-demo-4c8ef29e.natjo.workers.dev --media-storage r2
npm run cloud:test
npm run cloud:prepare -- --public-origin https://wpstudio-demo-4c8ef29e.natjo.workers.dev --media-storage r2 --variant second
npm run cloud:test
```

La seconde variante ajoute « Version de test 2 » au titre d'une actualité et
change le violet du PNG de démonstration en vert. Ces transformations concernent
uniquement des copies des artefacts publics et la projection candidate ; elles
n'écrivent pas dans WordPress. Les deux variantes partent de la même révision
éditoriale. Les URL R2 des deux couleurs sont distinctes et les anciennes images
doivent rester accessibles après rollback.

Les deux variantes R2 ont passé les tests dans le vrai runtime local Workers/D1/R2,
avec WordPress et MariaDB arrêtés : API, images, srcset, cache immutable, HEAD,
réponses conditionnelles 304 et chargement HTML dans Chrome. Les identifiants
préparés sont conservés dans `.local/demo/cloud/r2-prepared.json`, et le dernier
rapport R2 local dans `r2-local-test-report.json`.

## Publication et rollback testés à distance

```sh
npm run release:cycle -- --release IDENTIFIANT_BASE --candidate IDENTIFIANT_SECONDE_VARIANTE
```

Cette commande effectue de vraies mutations sur le seul Worker et la D1 de test
enregistrés dans `remote-resources.json`. Elle exige deux variantes auditées issues
du même état WordPress, et non des identifiants arbitraires. Elle :

1. Arrête les services locaux de la fixture pour prouver leur indépendance.
2. Prépare les dépendances D1 et médias avant publication du Worker.
3. Enregistre l'identifiant réel de chaque version déployée et sa configuration.
4. Compare les réponses API, HTML et images aux artefacts attendus.
5. Revient à la version A via `wrangler rollback`, puis contrôle de nouveau le site.
6. Vérifie que les projections A et B sont conservées dans D1 et teste Chrome.
7. Relance les services initiaux et vérifie que l'état éditorial n'a pas changé.

Un échec de préparation restaure la sélection locale précédente. Un échec pendant
ou après le déploiement déclenche une restauration de la version Worker connue.
Les vérifications attendent brièvement la cohérence des fichiers après un changement
de version et refusent tout écart persistant. Ce contrôle depuis un poste ne prouve
pas une activation atomique sur tous les points de présence Cloudflare.

Résultats du cycle distant réalisé avec les médias dans Static Assets :

- A : `cf-a1c07bcedd0a2e864464`.
- B : `cf-8920e744458de05e392f`, avec titre et image différents.
- Retour à A confirmé : JSON API, hashes des 13 pages et des fichiers/images.
- Projections des deux releases conservées, aucune suppression D1.
- WordPress/MariaDB arrêtés pendant le cycle, puis relancés ; empreinte des
  contenus éditoriaux identique avant et après.
- Chrome : pagination 2 → 4 → 5 et images correctes après restauration.

Un premier essai avait détecté un HTML non conforme à la version attendue ; la
restauration automatique a été exécutée et vérifiée. Le cycle suivant a réussi.
Les reçus de versions sont conservés dans `deployments/`. Ce premier cycle
n'incluait pas R2 ; le rapport courant décrit désormais le cycle R2 ci-dessous.

22 tests unitaires couvrent notamment les variantes sans écriture éditoriale,
les médias manquants/corrompus, les échecs d'import ou de déploiement, la sélection
d'une release conservée et les réponses HTML temporairement ou durablement
différentes de la version attendue.

## Résultats R2 distants du 16 décembre 2026

Après activation par l'utilisateur, le bucket a été créé et les deux variantes
R2 préparées ont été publiées puis restaurées :

- A : `cf-394539f53e19161859fb`, version Worker `3ab3b80f-fb8e-486b-a8b6-2248b3b68f89`.
- B : `cf-71df1f09a50c9271d849`, version Worker `2c5cd172-7911-46dc-8597-54a77d2857fb`.
- Retour à A vérifié avec WordPress/MariaDB arrêtés : 13 routes HTML, API D1,
  19 fichiers Static Assets et deux images actives dans R2.
- Les quatre objets des deux variantes restent accessibles après restauration,
  pour un volume total de **4 183 octets**. Les réponses correspondent aux hashes
  attendus, sans Set-Cookie ; HEAD et If-None-Match/304 sont corrects.
- Le cache Workers a renvoyé `X-Studio-Media-Cache: HIT` pour les quatre URL lors
  du contrôle suivant. Il s'agit d'une observation depuis ce poste, pas d'un
  benchmark global ou d'une mesure contrôlée froid/chaud.
- Les deux projections D1 sont conservées. Chrome charge les actualités 2 → 4 → 5
  et les images restaurées ; les nouvelles URL de B fonctionnent aussi après rollback.
- WordPress/MariaDB ont été relancés ; leur empreinte éditoriale est inchangée.

La propagation a nécessité quelques nouvelles lectures du HTML avant cohérence
complète ; aucun écart persistant n'a été accepté. Les résultats sont dans
`release-cycle-report.json`, `r2-cache-report.json` et `r2-prepared.json`.
Aucun objet ni aucune release n'est supprimé automatiquement ; la rétention et
la collecte restent à définir.

## Hausse tarifaire annoncée

La hausse de R2 Standard concerne le stockage hors quota inclus. Le quota gratuit
reste de 10 Go-mois de stockage, un million d'opérations de classe A et dix millions
de classe B par mois. Les 4 183 octets de ce prototype représentent une très petite
fraction du quota de stockage du compte. [Tarifs R2](https://developers.cloudflare.com/r2/pricing/).

Une souscription commencée avant le 1er janvier 2027 conserve le tarif de
0,015 $/Go-mois jusqu'au 15 mars 2027, puis passe à 0,0185 $/Go-mois. Une nouvelle
souscription à partir du 1er janvier utilise directement le nouveau tarif. Les
autres tarifs R2 sont inchangés ; la sortie de données reste gratuite.
[Annonce du 8 décembre 2026](https://developers.cloudflare.com/changelog/post/2026-12-08-r2-pricing-update/).

Références : [R2 depuis Workers](https://developers.cloudflare.com/r2/api/workers/workers-api-usage/),
[tarification R2](https://developers.cloudflare.com/r2/pricing/),
[rollback Workers et ressources liées](https://developers.cloudflare.com/workers/versions-and-deployments/rollbacks/).
