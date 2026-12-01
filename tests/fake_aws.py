#!/usr/bin/env python3
"""Faux AWS CLI pour les tests : renvoie des données fictives et journalise chaque appel."""
import json, os, sys
args = sys.argv[1:]
with open(os.environ.get("FAKE_AWS_LOG", "/tmp/fake_aws.log"), "a") as f:
    f.write(" ".join(args) + "\n")
svc, op = args[0], args[1]
region = args[args.index("--region") + 1] if "--region" in args else None
P = "eu-west-3"
def out(o): print(json.dumps(o)); sys.exit(0)
if (svc, op) == ("sts", "get-caller-identity"):
    out({"Account": "123456789012", "Arn": "arn:aws:iam::123456789012:role/ReadOnly"})
if (svc, op) == ("ec2", "describe-regions"):
    out({"Regions": [{"RegionName": P}, {"RegionName": "us-east-1"}]})
if region != P:
    if (svc, op) == ("opensearch", "list-domain-names") and region == "us-east-1":
        print("An error occurred (AccessDeniedException) when calling ListDomainNames", file=sys.stderr); sys.exit(254)
    out({})
if (svc, op) == ("eks", "list-clusters"):
    out({"clusters": ["prod", "staging", "dev"]})
if (svc, op) == ("eks", "describe-cluster"):
    n = args[args.index("--name") + 1]
    d = {"prod": ("1.33", "EXTENDED", {"env": "prod"}), "staging": ("1.34", "EXTENDED", {"env": "staging"}),
         "dev": ("1.34", "STANDARD", {"env": "dev"})}[n]
    out({"cluster": {"name": n, "version": d[0], "upgradePolicy": {"supportType": d[1]}, "tags": d[2]}})
if (svc, op) == ("eks", "list-insights"):
    out({"insights": [{"name": "Kubernetes version skew", "kubernetesVersion": "1.35",
                       "insightStatus": {"status": "WARNING", "reason": "Node groups 2 versions behind"}},
                      {"name": "Deprecated APIs removed in 1.35", "kubernetesVersion": "1.35",
                       "insightStatus": {"status": "PASSING", "reason": "No deprecated API usage"}}]})
if (svc, op) == ("rds", "describe-db-instances"):
    out({"DBInstances": [
        {"DBInstanceIdentifier": "prod-mysql", "Engine": "mysql", "EngineVersion": "8.0.35",
         "DBInstanceClass": "db.r6g.xlarge", "MultiAZ": True,
         "EngineLifecycleSupport": "open-source-rds-extended-support", "TagList": [{"Key": "env", "Value": "prod"}]},
        {"DBInstanceIdentifier": "app-pg16", "Engine": "postgres", "EngineVersion": "16.4",
         "DBInstanceClass": "db.t4g.medium", "MultiAZ": False},
        {"DBInstanceIdentifier": "legacy-pg13", "Engine": "postgres", "EngineVersion": "13.15",
         "DBInstanceClass": "db.m5.large", "MultiAZ": False,
         "EngineLifecycleSupport": "open-source-rds-extended-support-disabled"},
        {"DBInstanceIdentifier": "aurora-sls-1", "Engine": "aurora-mysql",
         "EngineVersion": "5.7.mysql_aurora.2.11.2", "DBInstanceClass": "db.serverless",
         "DBClusterIdentifier": "aurora-sls", "MultiAZ": False},
        {"DBInstanceIdentifier": "docs-1", "Engine": "docdb", "EngineVersion": "3.6.0",
         "DBInstanceClass": "db.r5.large"},
        {"DBInstanceIdentifier": "wp-maria", "Engine": "mariadb", "EngineVersion": "10.6.14",
         "DBInstanceClass": "db.t3.micro"},
        {"DBInstanceIdentifier": "erp-sql", "Engine": "sqlserver-se", "EngineVersion": "15.00",
         "DBInstanceClass": "db.m5.xlarge"}]})
if (svc, op) == ("rds", "describe-db-clusters"):
    out({"DBClusters": [{"DBClusterIdentifier": "aurora-sls",
                         "ServerlessV2ScalingConfiguration": {"MinCapacity": 0.5, "MaxCapacity": 8}}]})
if (svc, op) == ("elasticache", "describe-cache-clusters"):
    out({"CacheClusters": [
        {"CacheClusterId": "sessions-001", "ReplicationGroupId": "sessions", "Engine": "redis",
         "EngineVersion": "5.0.6", "CacheNodeType": "cache.r6g.large", "NumCacheNodes": 1},
        {"CacheClusterId": "sessions-002", "ReplicationGroupId": "sessions", "Engine": "redis",
         "EngineVersion": "5.0.6", "CacheNodeType": "cache.r6g.large", "NumCacheNodes": 1},
        {"CacheClusterId": "cache-valkey", "Engine": "valkey", "EngineVersion": "8.0",
         "CacheNodeType": "cache.t4g.small", "NumCacheNodes": 1}]})
if (svc, op) == ("opensearch", "list-domain-names"):
    out({"DomainNames": [{"DomainName": "logs"}, {"DomainName": "search"}]})
if (svc, op) == ("opensearch", "describe-domains"):
    out({"DomainStatusList": [
        {"DomainName": "logs", "EngineVersion": "Elasticsearch_7.4",
         "ClusterConfig": {"InstanceType": "r6g.large.search", "InstanceCount": 3}},
        {"DomainName": "search", "EngineVersion": "Elasticsearch_6.8",
         "ClusterConfig": {"InstanceType": "m6g.large.search", "InstanceCount": 2,
                           "DedicatedMasterEnabled": True, "DedicatedMasterType": "m6g.large.search",
                           "DedicatedMasterCount": 3}}]})
if (svc, op) == ("lambda", "list-functions"):
    out({"Functions": [{"FunctionName": "old-cron", "Runtime": "python3.9"},
                       {"FunctionName": "api", "Runtime": "nodejs22.x"},
                       {"FunctionName": "worker", "Runtime": "python3.12"},
                       {"FunctionName": "img", "PackageType": "Image"}]})
print(f"unexpected call {args}", file=sys.stderr); sys.exit(2)
