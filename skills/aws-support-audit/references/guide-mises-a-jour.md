# Guide de mise à jour par service

Points de vigilance à reprendre dans le plan. Ce sont des repères : renvoie toujours vers la page AWS citée dans le JSON (`source_dates`, `comportement_*.sourceUrl`) et invite à tester hors production d'abord.

## Règles communes

- Toujours une sauvegarde ou un snapshot manuel juste avant.
- Tester la nouvelle version sur une copie (staging, clone, restauration de snapshot) avec l'application réelle.
- Une montée de version majeure imposée par AWS en fin de support est le pire scénario : elle arrive à une date fixée par AWS, pas par l'équipe.

## EKS (Kubernetes)

- Le control plane monte **une version mineure à la fois** (1.33 → 1.34 → 1.35). Prévoir plusieurs étapes si le cluster a du retard.
- Lire les « upgrade insights » du cluster (`insights_mise_a_jour`) : statut `ERROR` ou `WARNING` = bloquant à traiter avant (API dépréciées, décalage de versions des nœuds, add-ons).
- Ordre habituel : control plane, puis add-ons (VPC CNI, CoreDNS, kube-proxy, pilotes EBS/EFS), puis groupes de nœuds ou Karpenter.
- Vérifier la compatibilité des charts Helm et opérateurs installés (ingress, cert-manager, monitoring) avec la version cible.
- `politique_mise_a_jour` = `STANDARD` : pas de surcoût, mais AWS monte automatiquement le control plane à la fin du support standard. `EXTENDED` (par défaut) : facturation à 0,60 $/h au lieu de 0,10 $/h, puis montée automatique à la fin du support étendu.

## RDS et Aurora (MySQL, PostgreSQL, MariaDB)

- Montée de version majeure : idéalement avec un **Blue/Green Deployment** (copie synchronisée, bascule en une minute environ), sinon en place pendant une fenêtre de maintenance.
- Vérifier les extensions PostgreSQL, les paramètres personnalisés (nouveau parameter group pour la version cible) et les drivers côté application.
- Le surcoût est **par vCPU** : une instance Multi-AZ paie aussi pour la standby. Les Reserved Instances ne couvrent pas ce surcoût.
- MariaDB n'a pas de support étendu payant : à la fin du support, AWS planifie une montée de version automatique.
- MySQL 8.0 est en support étendu depuis le 1er août 2026 : c'est souvent le plus gros poste chez les SaaS. Cible habituelle : MySQL 8.4.

## DocumentDB

- La version 3.6 est en support étendu depuis le 31 mars 2026.
- Montée de version majeure **en place** possible de 3.6 ou 4.0 vers 5.0, en gardant endpoints, stockage et tags. Non disponible pour les clusters globaux et élastiques.
- Avant une montée depuis 3.6 : recréer les utilisateurs dont le nom contient un point, remplacer les instances r4 par des r5.

## ElastiCache (Redis OSS)

- Redis OSS 4 et 5 sont en support étendu depuis le 1er février 2026, Redis OSS 6 y passe le 1er février 2027.
- Valkey est conçu comme remplaçant direct de Redis OSS 7, et ElastiCache permet une montée « cross-engine » de Redis OSS vers Valkey en gardant les endpoints. Depuis Redis OSS 5.0.6 et plus, AWS annonce une montée sans interruption.
- Vérifier les commandes utilisées par l'application et la configuration (mode cluster activé ou non : pas de bascule directe de l'un à l'autre).
- Le support étendu ne concerne que Redis OSS : Valkey et Memcached ne sont pas facturés.

## OpenSearch Service (OpenSearch et Elasticsearch)

- Les anciennes versions d'Elasticsearch et d'OpenSearch (jusqu'à 7.8 et 2.9 environ) sont en support étendu. Depuis le 7 novembre 2026, pour la plupart d'entre elles, le surcoût **égale le prix des instances** : la facture des instances double (le stockage n'est pas concerné).
- La montée se fait domaine par domaine, parfois en plusieurs sauts de version. Prendre un snapshot manuel avant.
- Vérifier les clients (bibliothèques Elasticsearch qui refusent de parler à OpenSearch), les plugins et les templates d'index.
- UltraWarm et le stockage froid ne sont pas chiffrés par le script.

## Lambda

- Pas de surcoût, mais un runtime déprécié ne reçoit plus de correctifs de sécurité.
- Deux dates comptent : `blocage_creation` (plus de nouvelles fonctions sur ce runtime) et `blocage_mise_a_jour` (plus de mise à jour du code des fonctions existantes). Après la seconde, un correctif urgent devient impossible sans changer de runtime.
- Changer le runtime puis tester : dépendances natives, version du SDK AWS embarquée, comportement des bibliothèques.
