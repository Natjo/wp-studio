# Installation depuis Git et paquet portable

> Mise à jour du 18 décembre : voir la [direction Starter / Forge / Studio](STARTER-FORGE-STUDIO.md).
> L’interface de préparation est envisagée dans Forge et le moteur d’export est
> commun à Forge et Studio ; le plugin compagnon proposé ici devient optionnel.

Direction produit du 17 décembre 2026. **Contrat proposé, pas fonctionnalité Git
implémentée.** La préparation du paquet Andera est mise de côté à la demande de
l’utilisateur. Le projet source et le starter ne sont pas modifiés par cette
proposition.

## Un projet, deux modes de livraison

Le mode courant doit permettre d’associer un dépôt à un site Studio. Le code est
identifié par un commit exact ; la base et les médias proviennent d’une
sauvegarde privée autorisée. Un `.wpstudio` autonome rassemble ces mêmes éléments
pour le transport manuel ou hors ligne. Les deux modes produisent une même
description de livraison et utilisent **le même moteur d’installation**.

```mermaid
flowchart LR
  G[Code issu de Git + sauvegarde privée + médias] --> L[Livraison versionnée]
  P[Archive .wpstudio autonome] --> L
  L --> V[Vérification et diagnostic]
  V --> I[Installation locale isolée]
  I --> W[WordPress dans Studio]
```

L’identité du projet reste la même lorsqu’on passe d’une livraison depuis Git à
un paquet portable. L’import ne doit pas créer un doublon ni remplacer
silencieusement une copie éditoriale existante.

## Répartition des éléments

| Élément | Provenance |
| --- | --- |
| Thème, extensions et dépendances de code | Dépôt et/ou artefact privé préparé par l’agence |
| CSS, JavaScript et autres fichiers compilés | Build vérifié de la version de code livrée |
| Base, contenus, ACF, menus et traductions | Sauvegarde privée cohérente |
| Originaux et variantes des médias | Sauvegarde ou stockage privé avec index de fichiers |
| Identité, versions, compatibilité et empreintes | Description de livraison commune et authentifiée |
| Exécutables PHP/MariaDB | Moteur Studio compatible, distribué séparément du site |

Le dépôt ne suffit pas à lui seul : les uploads du starter sont exclus de Git.
Les dépendances absentes du dépôt, notamment certaines extensions sous licence
et les fichiers de build, doivent être fournies explicitement. Les identifiants
Git et les licences agence ne sont pas distribués au client.

Pour le prototype développeur, la source peut être un checkout local ou une
référence Git accessible au développeur. La distribution client doit permettre
au service agence de récupérer le dépôt, préparer et authentifier les artefacts
puis autoriser leur téléchargement privé. Le client choisit son site dans Studio
sans gérer Git, des clés SSH ou un environnement de compilation.

## Travail proposé dans le starter

1. Fournir une description portable de son identité, du thème actif, de ses
   extensions, versions nécessaires, chemins de code et dépendances compilées.
   Les noms et versions doivent être lus dans le projet réel.
2. Fournir un diagnostic reproductible : cœur disponible, build complet,
   extensions présentes, médias et tables associés, besoins particuliers.
3. Ajouter un plugin compagnon `wp-static-bridge`, réutilisable dans les sites
   existants. Il expose l’inventaire et les adaptations nécessaires à Studio.
   Le même contrat sert à préparer la livraison Git et le paquet autonome.
4. Définir des adaptations testées pour WordPress, ACF et WPML, puis les autres
   extensions fréquentes. Préserver leurs types de données, options et tables
   nécessaires au fonctionnement. Déclarer explicitement les secrets qui doivent
   être exclus ou renouvelés ; les informations inconnues sont signalées.
5. Tester une restauration réelle et une mise à jour de code avec conservation
   des contenus, menus, médias et traductions, avant de déclarer la compatibilité.

Le plugin `wp-static` existant exporte du HTML et des ressources publiques. Cette
fonction pourra être réutilisée pour la publication ; elle ne constitue pas à
elle seule une sauvegarde permettant de restaurer un WordPress éditable.

Les sites issus du starter deviennent les premiers cas standardisés. Un site
WordPress existant peut bénéficier du même plugin et du même diagnostic sans
réécriture obligatoire du thème. La compatibilité avec tous les plugins,
multisites et architectures n’est pas présumée.

## Restauration et mises à jour

L’installation initiale restaure une copie cohérente et crée sa configuration
locale et ses comptes. Les réglages utiles des extensions sont préservés.
L’incident WPML rencontré sur la capture Andera montre la limite d’un nettoyage
général qui transforme des objets de configuration en valeurs nulles : la
politique doit connaître la donnée qu’elle retire et vérifier le rendu après
restauration.

Une mise à jour Git doit porter sur une version technique précise, avec
sauvegarde, contrôle préalable et migrations déclarées si nécessaire. Elle
conserve la base éditoriale courante et les médias. La restauration d’une
sauvegarde complète est une opération distincte ; elle ne doit pas accompagner
chaque mise à jour de code.

Les signatures, empreintes, contrôles d’archives et garde-fous du moteur existant
sont conservés. Une URL Git ou un paquet ne confère pas un droit de publication
Cloudflare : les autorisations du service agence restent séparées.

## Ordre de réalisation

1. Définir et valider le contrat de livraison commun et ses cas de compatibilité.
2. Préparer le diagnostic et le plugin compagnon sur le starter, avec un export
   et une restauration de référence incluant ACF et WPML.
3. Raccorder le fournisseur de code Git à cette même installation.
4. Faire du `.wpstudio` la variante autonome du contrat, avec les mêmes tests.
5. Reprendre Andera et vérifier le passage entre les deux sites dans Studio.

Critères de réussite : installer la même livraison par Git ou par fichier donne
le même site ; mettre à jour le code préserve une saisie récente ; les données
privées et licences source ne fuient pas ; aucun site existant n’est écrasé et
aucun accès Git ou Cloudflare agence n’est nécessaire au client.

Premier relevé du code existant : [inventaire des fonctions dynamiques du starter](audits/STARTER-DYNAMIC-FUNCTIONS.md).
