# Audit du support étendu AWS : compte de démonstration fictif, 1er décembre 2026

> Exemple de rapport produit par le skill en mode démo (`--demo`). Le compte est **fictif** (un SaaS B2B en série A, 3 régions), mais les tarifs et les dates de fin de support sont les vrais, publiés par AWS.

## En bref

Ce compte paie **7 048 à 8 019 $ par mois** de support étendu, soit **85 000 à 96 000 $ par an**, pour 17 ressources restées sur des versions en fin de support. Rien n'est cassé : AWS facture simplement le maintien des anciennes versions. Trois autres ressources basculent bientôt (+645 $ par mois), dont un cluster EKS **cette nuit**. Action n°1 : monter les trois bases MySQL 8.0 en 8.4, ce qui économise à lui seul 2 240 $ par mois.

## À traiter en premier

| Priorité | Ressource | Région | Version | Situation | Surcoût / mois | Action |
|---|---|---|---|---|---|---|
| 1 | prod-core-mysql, sa réplique, staging-core-mysql | eu-west-3 | MySQL 8.0 | Support étendu depuis le 1er août 2026 (Multi-AZ : la standby paie aussi) | **2 240 $** | Passer en MySQL 8.4 via Blue/Green |
| 2 | prod-eu, edge-us, staging-eu, preview-envs | eu-west-3, us-east-1 | EKS 1.32 et 1.33 | Control plane facturé 0,60 $/h au lieu de 0,10 $/h | **1 460 $** | Monter version par version, en commençant par les clusters hors prod |
| 3 | analytics-pg13 | eu-west-1 | PostgreSQL 13 | Support étendu, 16 vCPU facturés | **1 308 $** | Passer en PostgreSQL 16 ou 17 |
| 4 | sessions (3 nœuds) | eu-west-3 | Redis OSS 5 | Support étendu depuis le 1er février 2026 | **839 $** | Passer en Valkey, sans interruption depuis la 5.0.6 |
| 5 | billing-aurora (2 instances) | eu-west-3 | Aurora PostgreSQL 13 | Support étendu | **689 $** | Passer en Aurora PostgreSQL 16 via Blue/Green |
| 6 | reporting-sls | eu-west-1 | Aurora MySQL 5.7 (Serverless v2) | 3e année de support étendu | **139 à 1 110 $** (estimation basse) | Passer en Aurora MySQL 3 (compatible 8.0) |
| 7 | events-docdb (2 instances) | eu-west-3 | DocumentDB 3.6 | Support étendu depuis le 31 mars 2026 | **374 $** | Montée en place vers 5.0 |
| 8 | app-logs | eu-west-3 | Elasticsearch 7.4 | Depuis le 7 novembre 2026, le surcoût égale le prix des instances | **non chiffré : la facture des 6 instances double** | Migrer vers OpenSearch 2.x |

## Ce qui arrive dans les 180 jours

| Date | Ressource | Ce qui change | Surcoût / mois |
|---|---|---|---|
| **2 décembre 2026 (demain, 1h heure de Paris)** | ml-sandbox (EKS 1.34, dev) | Passage en support étendu | 365 $ |
| 1er février 2027 | queues (2 nœuds Redis OSS 6) | Passage en support étendu | 280 $ |
| 30 mai 2027 | 2 Lambda en Node.js 22 | Fin du support du runtime | 0 $ (risque sécurité) |

`ml-sandbox` est un cluster de dev : s'il ne sert plus, le supprimer avant cette nuit évite la bascule.

## Plan de mise à jour

### 1. MySQL 8.0 vers 8.4 (2 240 $ par mois)
- Commencer par `staging-core-mysql` pour valider l'application, les requêtes et le driver.
- Pour `prod-core-mysql`, utiliser un Blue/Green Deployment : AWS crée une copie synchronisée en 8.4, et la bascule prend environ une minute. La réplique suit.
- Créer avant un parameter group 8.4 qui reprend vos paramètres personnalisés.

### 2. EKS (1 460 $ par mois, 1 825 $ dès demain)
- Le control plane monte d'une version mineure à la fois : 1.32 → 1.33 → 1.34 → 1.35 pour `prod-eu` et `edge-us`.
- **Bloquant sur prod-eu** : 2 workloads utilisent encore l'API `flowcontrol.apiserver.k8s.io/v1beta3`, supprimée en 1.33. À corriger avant toute montée.
- **Point de vigilance sur prod-eu** : le groupe de nœuds `legacy-ng` tourne encore en kubelet 1.30. À mettre à jour ou à remplacer en premier.
- `edge-us` n'a aucun bloquant détecté : c'est un bon candidat pour commencer côté prod.
- `preview-envs` et `ml-sandbox` sont des clusters de dev : les monter directement, ou les supprimer s'ils ne servent plus.

### 3. PostgreSQL 13 : analytics-pg13 et billing-aurora (1 997 $ par mois)
- Vérifier les extensions installées et leur compatibilité avec la version cible.
- Blue/Green pour `billing-aurora` (prod, facturation) ; pour `analytics-pg13`, une montée en place dans une fenêtre de maintenance peut suffire si l'analytique tolère une coupure.

### 4. Redis OSS 5 vers Valkey (839 $ par mois)
- ElastiCache permet de passer de Redis OSS à Valkey en gardant les endpoints, sans interruption depuis la version 5.0.6.
- Traiter `queues` (Redis 6) dans la foulée pour éviter les 280 $ supplémentaires de février.

### 5. Aurora MySQL 5.7 Serverless v2 (139 à 1 110 $ par mois)
- 3e année de support étendu : AWS ne publie pas encore le tarif de cette année pour eu-west-1, le montant est une estimation basse au tarif des années 1-2.
- Cible : Aurora MySQL 3 (compatible MySQL 8.0), via Blue/Green.

### 6. DocumentDB 3.6 vers 5.0 (374 $ par mois)
- Montée de version majeure en place possible, en gardant endpoints, stockage et tags.
- Avant : recréer les utilisateurs dont le nom contient un point.

### 7. Elasticsearch 7.4 (facture instances doublée)
- Snapshot manuel, puis montée vers OpenSearch 2.x. Vérifier que les clients applicatifs acceptent OpenSearch.

## Lambda

| Runtime | Fonctions | Situation | Blocage des mises à jour |
|---|---|---|---|
| Python 3.9 | 4 (dont `stripe-webhook` et `invoice-pdf-generator`) | Déprécié depuis le 15 décembre 2025 | 31 août 2027 |
| Node.js 18 | 3 | Déprécié depuis le 1er septembre 2025 | 31 août 2027 |
| Node.js 20 | 1 | Déprécié depuis le 30 avril 2026 | 31 août 2027 |
| Node.js 22 | 2 | Fin de support le 30 mai 2027 | 31 août 2027 |

Pas de surcoût, mais plus de correctifs de sécurité. Après le 31 août 2027, impossible de corriger `stripe-webhook` en urgence sans changer de runtime.

## Ce que l'audit n'a pas vu

- Le surcoût d'`app-logs` (Elasticsearch 7.4) n'est pas chiffré : il égale le prix des instances, que le script ne récupère pas.
- Montants en USD, tarifs publics hors taxes, remises et prix négociés.
- Aurora Serverless v2 : fourchette entre la capacité minimale et maximale configurée (2 à 16 ACU).

## Sources

- Dates de fin de support : [awslabs/aws-service-eol-data](https://github.com/awslabs/aws-service-eol-data)
- Tarifs du support étendu : [awslabs/aws-service-extended-support-pricing](https://github.com/awslabs/aws-service-extended-support-pricing)

---
Besoin d'un coup de main pour ces montées de version ? [scale-app.cloud](https://scale-app.cloud)
