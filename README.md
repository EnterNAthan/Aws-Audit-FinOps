# aws-support-audit

**Branche Claude sur ton compte AWS. En 3 minutes, il te dit combien te coûte le support étendu, et quoi faire.**

Quand une version sort du support standard (Kubernetes 1.32, MySQL 8.0, PostgreSQL 13, Redis 5, Elasticsearch 7…), AWS bascule la ressource **automatiquement** en support étendu payant. Rien ne casse. La facture, elle, grimpe : un cluster EKS passe de 0,10 $ à 0,60 $ de l'heure, une base RDS paie un supplément par vCPU, standby Multi-AZ comprise.

Ce skill pour Claude Code scanne ton compte en **lecture seule**, chiffre le surcoût avec les vrais tarifs AWS et te rend un plan de mise à jour priorisé, en français.

## Ce que ça donne

Sur le compte de démonstration (un SaaS fictif en série A, 3 régions) :

> **7 048 à 8 019 $ par mois de support étendu, soit 85 000 à 96 000 $ par an**, sur 17 ressources.
> Action n°1 : passer 3 bases MySQL 8.0 en 8.4, soit 2 240 $ économisés par mois.

| Ressource | Version | Surcoût / mois |
|---|---|---|
| 3 bases MySQL (prod Multi-AZ, réplique, staging) | MySQL 8.0 | 2 240 $ |
| 4 clusters EKS | 1.32 et 1.33 | 1 460 $ |
| Base analytique | PostgreSQL 13 | 1 308 $ |
| Cache de sessions (3 nœuds) | Redis OSS 5 | 839 $ |
| Base de facturation | Aurora PostgreSQL 13 | 689 $ |

[Lire le rapport complet de la démo](examples/rapport-demo.md)

## Essayer en 1 minute, sans compte AWS

```
/plugin marketplace add EnterNAthan/Aws-Audit-FinOps
/plugin install aws-support-audit@scaleapp
```

Puis demande à Claude :

> Lance la démo de l'audit du support étendu AWS

Le compte est fictif, mais les tarifs et les dates de fin de support sont les vrais. Aucun AWS CLI n'est nécessaire.

## Lancer sur ton vrai compte

Prérequis : AWS CLI v2 configuré et Python 3.8 ou plus (aucune bibliothèque à installer). Demande à Claude :

> Audite le support étendu de mon compte AWS

ou, pour cibler :

> Audite le support étendu AWS avec le profil `prod-readonly`, régions eu-west-3 et eu-west-1

Claude vérifie le compte, lance le scan, puis écrit `rapport-support-etendu-AAAA-MM-JJ.md` dans ton dossier.

## Ce qu'il analyse

| Service | Ce qui est vérifié |
|---|---|
| EKS | Version, politique de mise à jour, surcoût, « upgrade insights » (bloquants avant la montée de version) |
| RDS (MySQL, PostgreSQL, MariaDB) | Version majeure, Multi-AZ, support étendu activé ou non, surcoût par vCPU |
| Aurora (provisionné et Serverless v2) | Version majeure, surcoût par vCPU ou fourchette selon les ACU |
| DocumentDB | Version, surcoût par vCPU |
| ElastiCache (Redis OSS) | Version, type et nombre de nœuds, surcoût |
| OpenSearch / Elasticsearch | Version, instances, surcoût |
| Lambda | Runtimes dépréciés ou bientôt dépréciés, dates de blocage |

Les dates de fin de support et les tarifs viennent des jeux de données publiés par awslabs : [aws-service-eol-data](https://github.com/awslabs/aws-service-eol-data) et [aws-service-extended-support-pricing](https://github.com/awslabs/aws-service-extended-support-pricing). Ils sont téléchargés à chaque scan, donc le skill reste à jour sans nouvelle version.

## Sécurité

- Le script n'utilise que des appels `describe-`, `list-` et `get-`. Toute autre opération est **refusée dans le code** avant d'être lancée (voir `Aws.call` dans `scan.py` et le test `ReadOnlyGuard`).
- Claude a pour consigne de ne jamais modifier le compte : il te donne les commandes, tu les lances.
- Conseillé : utiliser un rôle en lecture seule. La politique AWS `ReadOnlyAccess` suffit, ou cette politique minimale :

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": [
      "sts:GetCallerIdentity",
      "ec2:DescribeRegions",
      "eks:ListClusters", "eks:DescribeCluster", "eks:ListInsights",
      "rds:DescribeDBInstances", "rds:DescribeDBClusters",
      "elasticache:DescribeCacheClusters",
      "es:ListDomainNames", "es:DescribeDomains",
      "lambda:ListFunctions"
    ],
    "Resource": "*"
  }]
}
```

## Utiliser le script seul

```bash
python3 skills/aws-support-audit/scripts/scan.py --profile mon-profil --regions eu-west-3 --out scan.json
python3 skills/aws-support-audit/scripts/scan.py --demo --out scan.json   # compte fictif
```

Options : `--services eks,rds,elasticache,opensearch,lambda`, `--horizon 180` (jours à anticiper), `--data-dir` (jeux de données téléchargés à la main, si GitHub est bloqué), `--no-insights`.

## Limites

- Tarifs publics en USD, hors taxes, remises et prix négociés.
- Aurora Serverless v2 : fourchette entre la capacité minimale et maximale configurée.
- OpenSearch : quand le surcoût égale le prix des instances (anciennes versions depuis le 7 novembre 2026), le montant n'est pas chiffré ; UltraWarm n'est pas compté.
- Non analysés : Oracle, SQL Server, MSK, Amazon MQ, EMR (pas de support étendu payant ou modèle différent).
- Les jeux de données awslabs sont une republication des données AWS, pas une API officielle.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Les tests utilisent un faux AWS CLI (`tests/fake_aws.py`) et vérifient les calculs à la main ainsi que le refus des opérations d'écriture.

---

Fait par [ScaleApp](https://scale-app.cloud), infra cloud et Kubernetes pour les SaaS. Licence MIT.
