#!/usr/bin/env python3
"""Inventaire en LECTURE SEULE des ressources AWS concernées par le support étendu.

Ce script :
  1. liste vos ressources EKS, RDS, Aurora, DocumentDB, ElastiCache, OpenSearch et Lambda
     avec l'AWS CLI, uniquement via des appels describe-, list- et get- ;
  2. croise leurs versions avec les dates de fin de support et les tarifs du support étendu
     publiés par awslabs (aws-service-eol-data et aws-service-extended-support-pricing) ;
  3. écrit un fichier JSON que Claude lit pour rédiger le rapport.

Il ne modifie rien. Toute commande AWS qui n'est pas en lecture est refusée avant d'être lancée.
Dépendances : Python 3.8+ (bibliothèque standard uniquement) et AWS CLI v2.
"""

import argparse
import calendar
import concurrent.futures
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

EOL_URL = "https://raw.githubusercontent.com/awslabs/aws-service-eol-data/main/data/eol.json"
PRICING_URL = ("https://raw.githubusercontent.com/awslabs/aws-service-extended-support-pricing/"
               "main/data/pricing.json")
HOURS_PER_MONTH = 730
EKS_STANDARD_RATE = 0.10  # $/cluster-heure en support standard (le jeu de prix donne le total étendu)
READ_ONLY_PREFIXES = ("describe-", "list-", "get-")


# --------------------------------------------------------------------------- AWS CLI (lecture seule)

class AwsError(Exception):
    pass


class Aws:
    def __init__(self, profile=None, binary="aws"):
        self.profile = profile
        self.binary = binary

    def call(self, service, operation, region=None, args=()):
        if not operation.startswith(READ_ONLY_PREFIXES):
            raise AwsError(f"Refusé : '{service} {operation}' n'est pas une opération en lecture.")
        cmd = [self.binary, service, operation, "--output", "json", "--no-cli-pager"]
        if region:
            cmd += ["--region", region]
        if self.profile:
            cmd += ["--profile", self.profile]
        cmd += list(args)
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            raise AwsError(f"{service} {operation} ({region}) : délai dépassé")
        if res.returncode != 0:
            msg = (res.stderr or res.stdout).strip().splitlines()
            raise AwsError(msg[-1] if msg else f"code retour {res.returncode}")
        out = res.stdout.strip()
        return json.loads(out) if out else {}


class DemoAws(Aws):
    """Compte AWS fictif (demo_account.json) : même interface, aucun appel réseau vers AWS."""

    def __init__(self, path):
        super().__init__()
        with open(path, encoding="utf-8") as f:
            self.d = json.load(f)

    def call(self, service, operation, region=None, args=()):
        if not operation.startswith(READ_ONLY_PREFIXES):
            raise AwsError(f"Refusé : '{service} {operation}' n'est pas une opération en lecture.")
        d, args = self.d, list(args)
        arg = lambda k: args[args.index(k) + 1] if k in args else None  # noqa: E731
        if (service, operation) == ("sts", "get-caller-identity"):
            return d["identity"]
        if (service, operation) == ("ec2", "describe-regions"):
            return {"Regions": [{"RegionName": r} for r in d["regions"]]}
        if service == "eks":
            clusters = {c["name"]: c for c in d["eks"].get(region, [])}
            if operation == "list-clusters":
                return {"clusters": list(clusters)}
            c = clusters[arg("--name") or arg("--cluster-name")]
            if operation == "describe-cluster":
                return {"cluster": {"name": c["name"], "version": c["version"], "tags": c.get("tags", {}),
                                    "upgradePolicy": {"supportType": c["supportType"]}}}
            if operation == "list-insights":
                return {"insights": [{"name": i["name"], "kubernetesVersion": i["kubernetesVersion"],
                                      "insightStatus": {"status": i["status"], "reason": i["reason"]}}
                                     for i in c.get("insights", [])]}
        rds = d["rds"].get(region, {})
        if (service, operation) == ("rds", "describe-db-instances"):
            return {"DBInstances": rds.get("instances", [])}
        if (service, operation) == ("rds", "describe-db-clusters"):
            return {"DBClusters": rds.get("clusters", [])}
        if (service, operation) == ("elasticache", "describe-cache-clusters"):
            return {"CacheClusters": d["elasticache"].get(region, [])}
        doms = d["opensearch"].get(region, [])
        if (service, operation) == ("opensearch", "list-domain-names"):
            return {"DomainNames": [{"DomainName": x["DomainName"]} for x in doms]}
        if (service, operation) == ("opensearch", "describe-domains"):
            names = set(args[args.index("--domain-names") + 1:])
            return {"DomainStatusList": [x for x in doms if x["DomainName"] in names]}
        if (service, operation) == ("lambda", "list-functions"):
            return {"Functions": d["lambda"].get(region, [])}
        raise AwsError(f"démo : {service} {operation} non simulé")


# --------------------------------------------------------------------------- jeux de données

HERE = os.path.dirname(os.path.abspath(__file__))
WORK_DIR = os.path.join(tempfile.gettempdir(), "aws-support-audit")
BUNDLED_DATA = os.path.normpath(os.path.join(HERE, "..", "..", "..", "tests", "data"))


def load_json(name, url, data_dir, allow_bundled=False):
    if data_dir:
        with open(os.path.join(data_dir, name), encoding="utf-8") as f:
            return json.load(f)
    cached = os.path.join(WORK_DIR, name)
    if os.path.exists(cached) and time.time() - os.path.getmtime(cached) < 24 * 3600:
        with open(cached, encoding="utf-8") as f:
            return json.load(f)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "aws-support-audit"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read().decode("utf-8"))
        os.makedirs(WORK_DIR, exist_ok=True)
        with open(cached, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return data
    except Exception:  # noqa: BLE001
        bundled = os.path.join(BUNDLED_DATA, name)
        if allow_bundled and os.path.exists(bundled):
            print(f"GitHub injoignable : copie locale de {name} utilisée.", file=sys.stderr)
            with open(bundled, encoding="utf-8") as f:
                return json.load(f)
        raise


def parse_date(s):
    return dt.date.fromisoformat(s) if s else None


def add_months(d, months):
    y, m = divmod(d.month - 1 + months, 12)
    y += d.year
    m += 1
    return dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


class Lifecycle:
    """Index des dates de fin de support (aws-service-eol-data)."""

    def __init__(self, eol):
        self.meta = {k: eol.get(k) for k in ("schemaVersion", "lastUpdated", "generatedAt")}
        self.by_key = {}
        self.by_version = {}
        for e in eol["entries"]:
            self.by_key[(e["serviceCode"], e["engine"], e["versionNumber"])] = e
            self.by_version[(e["serviceCode"], e["version"])] = e

    def find(self, service_code, engine, version_candidates):
        """Premier candidat qui a des dates ; sinon premier candidat trouvé."""
        found = [self.by_key.get((service_code, engine, v)) for v in version_candidates]
        found = [e for e in found if e]
        for e in found:
            if any(ev["lifecycleEventType"] in ("STANDARD_SUPPORT_END", "END_OF_SUPPORT")
                   for ev in e["lifecycleEvents"]):
                return e
        return found[0] if found else None

    def find_lambda(self, runtime):
        return self.by_version.get(("lambda", runtime))


def events(entry):
    out = {}
    for ev in entry.get("lifecycleEvents", []):
        out[ev["lifecycleEventType"]] = ev
    return out


def lifecycle_state(entry, today):
    ev = events(entry)
    std = ev.get("STANDARD_SUPPORT_END") or ev.get("END_OF_SUPPORT")
    ext = ev.get("EXTENDED_SUPPORT_END")
    std_end = parse_date(std["date"]) if std else None
    ext_end = parse_date(ext["date"]) if ext else None
    if std_end is None:
        state = "standard_sans_date"
    elif today < std_end:
        state = "standard"
    elif ext_end and today < ext_end:
        state = "support_etendu"
    elif ext_end:
        state = "fin_support_etendu_depassee"
    else:
        state = "fin_de_support"
    return {
        "etat": state,
        "fin_support_standard": std_end.isoformat() if std_end else None,
        "fin_support_etendu": ext_end.isoformat() if ext_end else None,
        "jours_avant_fin_standard": (std_end - today).days if std_end else None,
        "comportement_fin_standard": (std or {}).get("behavior"),
        "comportement_fin_etendu": (ext or {}).get("behavior"),
        "blocage_creation": (ev.get("BLOCK_RESOURCE_CREATE") or {}).get("date"),
        "blocage_mise_a_jour": (ev.get("BLOCK_RESOURCE_UPDATE") or {}).get("date"),
        "version_recommandee_aws": entry.get("recommendedVersion"),
        "source_dates": (std or {}).get("behavior", {}).get("sourceUrl")
                        or (entry.get("provenance") or {}).get("sourceUrl"),
    }


class Pricing:
    """Tarifs du support étendu (aws-service-extended-support-pricing)."""

    def __init__(self, pricing):
        self.meta = {k: pricing.get(k) for k in ("schemaVersion", "lastUpdated")}
        self.services = pricing["services"]

    def find(self, service_code, engine, version, capacity_mode=None):
        for s in self.services:
            m = s["match"]
            if m["serviceCode"] != service_code or m.get("engine") != engine:
                continue
            if "capacityMode" in m and m["capacityMode"] != (capacity_mode or "provisioned"):
                continue
            if "versionNumbers" in m and version not in m["versionNumbers"]:
                continue
            return s
        return None


def tier_at(pricing_entry, version, std_end, when):
    """Palier tarifaire en vigueur à la date `when` (None si pas encore facturé)."""
    starts = (pricing_entry.get("tierStartDates") or {}).get(version)
    current = None
    for t in pricing_entry["tiers"]:
        if starts is not None and t["id"] in starts:
            start = parse_date(starts[t["id"]])
            if start is None:  # palier qui n'existe pas pour cette version
                continue
        else:
            if std_end is None:
                continue
            start = add_months(std_end, t["monthsFromEndOfStandardSupport"][0])
        if start <= when:
            current = (t, start)
    return current


def charge_start(pricing_entry, version, std_end):
    starts = (pricing_entry.get("tierStartDates") or {}).get(version) or {}
    first = pricing_entry["tiers"][0]["id"]
    if starts.get(first):
        return parse_date(starts[first])
    return std_end


# --------------------------------------------------------------------------- calcul du surcoût

def pick_rate(rates, tid, res):
    """Tarif du palier ; si le palier 3 n'est pas publié, retombe sur le palier 1-2 (estimation basse)."""
    rates = rates or {}
    if rates.get(tid) is not None:
        return rates[tid]
    if tid == "year3" and rates.get("year1_2") is not None:
        res["tarif_estime"] = ("tarif de l'année 3 non publié par AWS pour cette région : estimation basse "
                               "au tarif des années 1-2 (l'année 3 coûte souvent le double)")
        return rates["year1_2"]
    return None


def hourly_surcharge(service_code, p, tier, region, res):
    """Surcoût horaire en $ (min, max) ou (None, raison)."""
    tid = tier["id"]
    if service_code == "eks":
        return (tier["rate"] - EKS_STANDARD_RATE,) * 2, None

    if service_code in ("rds", "rds-aurora", "docdb") and res.get("capacity_mode") != "serverless-v2":
        vcpu = (p.get("instanceClassMapping") or {}).get(res["instance_class"], {}).get("vCPUs")
        if vcpu is None:
            return None, f"nombre de vCPU inconnu pour {res['instance_class']}"
        copies = 2 if res.get("multi_az") and service_code == "rds" else 1
        if service_code == "docdb":
            family = res["instance_class"].split(".")[1] if res["instance_class"].count(".") >= 2 else None
            rate = pick_rate(((p.get("instanceRates") or {}).get(region) or {}).get(family), tid, res)
        else:
            rate = pick_rate((p.get("regionalRates") or {}).get(region), tid, res)
        if rate is None:
            return None, f"pas de tarif publié pour {region} ({tid})"
        v = rate * vcpu * copies
        return (v, v), None

    if res.get("capacity_mode") == "serverless-v2":
        rate = pick_rate((p.get("regionalRates") or {}).get(region), tid, res)
        if rate is None:
            return None, f"pas de tarif Serverless v2 publié pour {region} ({tid})"
        lo, hi = res.get("acu_min"), res.get("acu_max")
        if lo is None or hi is None:
            return None, "capacité ACU inconnue"
        return (rate * lo, rate * hi), None

    if service_code == "elasticache":
        rate = pick_rate(((p.get("instanceRates") or {}).get(region) or {}).get(res["node_type"]), tid, res)
        if rate is None:
            return None, f"pas de tarif publié pour {res['node_type']} en {region}"
        v = rate * res["nodes"]
        return (v, v), None

    if service_code == "opensearch":
        if "instancePriceMultiplier" in tier:
            return None, ("surcoût égal au prix à la demande des instances (la facture instance double) ; "
                          "prix des instances non calculé par le script")
        rate = (p.get("regionalRates") or {}).get(region)
        if rate is None:
            return None, f"pas de tarif publié pour {region}"
        nf = p.get("normalizationFactors") or {}
        total = 0.0
        for itype, count in res["instances"]:
            size = itype.split(".")[1] if "." in itype else None
            if size not in nf:
                return None, f"facteur de normalisation inconnu pour {itype}"
            total += rate * nf[size] * count
        return (total, total), None

    return None, "service non tarifé"


def assess(res, lc, pr, today, horizon_days):
    """Ajoute à la ressource son état de support et son surcoût actuel / à venir."""
    sc, engine, cands = res["service_code"], res["engine"], res["version_candidates"]
    entry = lc.find(sc, engine, cands)
    if entry is None:
        res.update(etat="version_inconnue_du_jeu_de_donnees")
        return res
    version = entry["versionNumber"]
    res["version_majeure"] = version
    res.update(lifecycle_state(entry, today))
    std_end = parse_date(res["fin_support_standard"])

    opted_out = res.get("support_etendu_desactive", False)
    p = pr.find(sc, engine, version, res.get("capacity_mode"))
    res["source_tarif"] = p.get("sourceUrl") if p else None
    res["surcout_mensuel_usd"] = None
    res["surcout_mensuel_a_venir_usd"] = None

    if p is None or opted_out:
        if opted_out and res["etat"] == "standard":
            res["note_tarif"] = ("support étendu désactivé : pas de surcoût, mais mise à jour automatique "
                                 "de version majeure à la fin du support standard")
        elif opted_out:
            res["note_tarif"] = ("support étendu désactivé alors que la fin du support standard est passée : "
                                 "mise à jour automatique de version majeure prévue ou en cours")
        elif res["etat"] != "standard_sans_date":
            res["note_tarif"] = ("pas de support étendu payant pour ce service ou cette version : "
                                 "voir comportement_fin_standard (souvent une mise à jour automatique)")
        return res

    if res["etat"] == "support_etendu":
        t = tier_at(p, version, std_end, today)
        if t is None:
            start = charge_start(p, version, std_end)
            res["note_tarif"] = f"facturation à partir du {start}"
            t = tier_at(p, version, std_end, start)
            target = "surcout_mensuel_a_venir_usd"
        else:
            target = "surcout_mensuel_usd"
        if t:
            tier, start = t
            h, why = hourly_surcharge(sc, p, tier, res["region"], res)
            res["palier"] = tier["label"]
            if h:
                res[target] = [round(h[0] * HOURS_PER_MONTH, 2), round(h[1] * HOURS_PER_MONTH, 2)]
            else:
                res["note_tarif"] = why
            nxt = tier_at(p, version, std_end, add_months(today, 12))
            if nxt and nxt[0]["id"] != tier["id"]:
                res["palier_suivant"] = {"libelle": nxt[0]["label"], "debut": nxt[1].isoformat()}
    elif res["etat"] == "standard" and res["jours_avant_fin_standard"] <= horizon_days:
        start = charge_start(p, version, std_end)
        t = tier_at(p, version, std_end, start)
        res["debut_facturation"] = start.isoformat() if start else None
        if t:
            h, why = hourly_surcharge(sc, p, t[0], res["region"], res)
            if h:
                res["surcout_mensuel_a_venir_usd"] = [round(h[0] * HOURS_PER_MONTH, 2),
                                                      round(h[1] * HOURS_PER_MONTH, 2)]
            else:
                res["note_tarif"] = why
    return res


# --------------------------------------------------------------------------- collecte par service

def version_candidates(v):
    parts = re.findall(r"\d+", v or "")
    c = [v] if v else []
    if len(parts) >= 2:
        c.append(f"{parts[0]}.{parts[1]}")
    if parts:
        c.append(parts[0])
    return list(dict.fromkeys(c))


def tags_dict(tag_list):
    if isinstance(tag_list, dict):
        return tag_list
    return {t.get("Key"): t.get("Value") for t in (tag_list or [])}


def scan_eks(aws, region, with_insights):
    out = []
    names = aws.call("eks", "list-clusters", region).get("clusters", [])
    for name in names:
        c = aws.call("eks", "describe-cluster", region, ["--name", name])["cluster"]
        r = {
            "service": "EKS", "service_code": "eks", "engine": None, "region": region,
            "id": name, "version": c.get("version"),
            "version_candidates": [c.get("version")],
            "politique_mise_a_jour": (c.get("upgradePolicy") or {}).get("supportType", "EXTENDED"),
            "tags": c.get("tags") or {},
        }
        r["support_etendu_desactive"] = r["politique_mise_a_jour"] == "STANDARD"
        if with_insights:
            try:
                ins = aws.call("eks", "list-insights", region, [
                    "--cluster-name", name,
                    "--filter", json.dumps({"categories": ["UPGRADE_READINESS"]})])
                r["insights_mise_a_jour"] = [
                    {"nom": i.get("name"), "version_k8s": i.get("kubernetesVersion"),
                     "statut": (i.get("insightStatus") or {}).get("status"),
                     "raison": (i.get("insightStatus") or {}).get("reason")}
                    for i in ins.get("insights", [])]
            except AwsError as e:
                r["insights_mise_a_jour_erreur"] = str(e)
        out.append(r)
    return out


RDS_ENGINES = {
    "mysql": ("rds", "mysql"), "postgres": ("rds", "postgresql"), "mariadb": ("rds", "mariadb"),
    "aurora-mysql": ("rds-aurora", "mysql"), "aurora-postgresql": ("rds-aurora", "postgresql"),
    "aurora": ("rds-aurora", "mysql"), "docdb": ("docdb", None),
}


def scan_rds(aws, region):
    out, not_covered = [], []
    instances = aws.call("rds", "describe-db-instances", region).get("DBInstances", [])
    clusters = {}
    if any(i.get("DBInstanceClass") == "db.serverless" for i in instances):
        for c in aws.call("rds", "describe-db-clusters", region).get("DBClusters", []):
            clusters[c["DBClusterIdentifier"]] = c
    for i in instances:
        eng = i.get("Engine", "")
        if eng not in RDS_ENGINES:
            not_covered.append({"service": "RDS", "region": region, "id": i.get("DBInstanceIdentifier"),
                                "moteur": eng, "version": i.get("EngineVersion")})
            continue
        sc, engine = RDS_ENGINES[eng]
        label = {"rds": "RDS", "rds-aurora": "Aurora", "docdb": "DocumentDB"}[sc]
        r = {
            "service": label, "service_code": sc, "engine": engine, "region": region,
            "id": i.get("DBInstanceIdentifier"), "cluster": i.get("DBClusterIdentifier"),
            "moteur": eng, "version": i.get("EngineVersion"),
            "version_candidates": version_candidates(i.get("EngineVersion")),
            "instance_class": i.get("DBInstanceClass"), "multi_az": bool(i.get("MultiAZ")),
            "tags": tags_dict(i.get("TagList")),
        }
        if sc in ("rds", "rds-aurora"):
            r["support_etendu_desactive"] = (
                i.get("EngineLifecycleSupport") == "open-source-rds-extended-support-disabled")
        if i.get("DBInstanceClass") == "db.serverless":
            r["capacity_mode"] = "serverless-v2"
            cfg = (clusters.get(i.get("DBClusterIdentifier")) or {}).get(
                "ServerlessV2ScalingConfiguration") or {}
            r["acu_min"], r["acu_max"] = cfg.get("MinCapacity"), cfg.get("MaxCapacity")
        out.append(r)
    return out, not_covered


def scan_elasticache(aws, region):
    out = []
    for c in aws.call("elasticache", "describe-cache-clusters", region).get("CacheClusters", []):
        eng = c.get("Engine")
        out.append({
            "service": "ElastiCache", "service_code": "elasticache", "engine": eng, "region": region,
            "id": c.get("CacheClusterId"), "groupe_replication": c.get("ReplicationGroupId"),
            "moteur": eng, "version": c.get("EngineVersion"),
            "version_candidates": version_candidates(c.get("EngineVersion")),
            "node_type": c.get("CacheNodeType"), "nodes": c.get("NumCacheNodes") or 1,
        })
    return out


def scan_opensearch(aws, region):
    out = []
    names = [d["DomainName"] for d in
             aws.call("opensearch", "list-domain-names", region).get("DomainNames", [])]
    for k in range(0, len(names), 5):
        res = aws.call("opensearch", "describe-domains", region, ["--domain-names", *names[k:k + 5]])
        for d in res.get("DomainStatusList", []):
            ev = d.get("EngineVersion", "")
            kind, _, ver = ev.partition("_")
            cc = d.get("ClusterConfig") or {}
            inst = [(cc.get("InstanceType", ""), cc.get("InstanceCount") or 0)]
            if cc.get("DedicatedMasterEnabled"):
                inst.append((cc.get("DedicatedMasterType", ""), cc.get("DedicatedMasterCount") or 0))
            out.append({
                "service": "OpenSearch", "service_code": "opensearch", "engine": kind.lower(),
                "region": region, "id": d.get("DomainName"), "moteur": kind, "version": ver,
                "version_candidates": version_candidates(ver), "instances": inst,
                "ultrawarm_non_compte": bool(cc.get("WarmEnabled")),
            })
    return out


def scan_lambda(aws, region):
    funcs = aws.call("lambda", "list-functions", region).get("Functions", [])
    by_runtime = {}
    for f in funcs:
        rt = f.get("Runtime")
        if rt:
            by_runtime.setdefault(rt, []).append(f.get("FunctionName"))
    return [{"service": "Lambda", "region": region, "runtime": rt, "fonctions": sorted(v)}
            for rt, v in by_runtime.items()]


def assess_lambda(group, lc, today, horizon_days):
    e = lc.find_lambda(group["runtime"])
    if not e:
        group["etat"] = "runtime_inconnu_du_jeu_de_donnees"
        return group
    st = lifecycle_state(e, today)
    group.update(st)
    group["etat"] = ("deprecie" if st["etat"] in ("fin_de_support", "fin_support_etendu_depassee")
                     else st["etat"])
    group["a_signaler"] = group["etat"] == "deprecie" or (
        st["jours_avant_fin_standard"] is not None and st["jours_avant_fin_standard"] <= horizon_days)
    return group


# --------------------------------------------------------------------------- affichage en direct

def _days(r):
    d = r.get("jours_avant_fin_standard")
    return d if d is not None else 10 ** 6


SERVICES = ("rds", "eks", "elasticache", "opensearch", "lambda")
TITRES = {"rds": "RDS · Aurora · DocumentDB", "eks": "EKS (Kubernetes)", "elasticache": "ElastiCache",
          "opensearch": "OpenSearch / Elasticsearch", "lambda": "Lambda"}
LECTURES = {"rds": "rds describe-db-instances, describe-db-clusters",
            "eks": "eks list-clusters, describe-cluster, list-insights",
            "elasticache": "elasticache describe-cache-clusters",
            "opensearch": "opensearch list-domain-names, describe-domains",
            "lambda": "lambda list-functions"}
NOMS = {("rds", "mysql"): "MySQL", ("rds", "postgresql"): "PostgreSQL", ("rds", "mariadb"): "MariaDB",
        ("rds-aurora", "mysql"): "Aurora MySQL", ("rds-aurora", "postgresql"): "Aurora PostgreSQL",
        ("docdb", None): "DocumentDB", ("eks", None): "Kubernetes", ("elasticache", "redis"): "Redis",
        ("elasticache", "valkey"): "Valkey", ("elasticache", "memcached"): "Memcached",
        ("opensearch", "opensearch"): "OpenSearch", ("opensearch", "elasticsearch"): "Elasticsearch"}


def usd(x):
    return f"{x:,.0f}".replace(",", " ") + " $"


def fourchette(v):
    return usd(v[0]) if round(v[0]) == round(v[1]) else f"{usd(v[0])[:-2]} à {usd(v[1])}"


def ligne(r):
    nom = NOMS.get((r["service_code"], r["engine"]), r.get("moteur") or r["service"])
    ver = f"{nom} {r.get('version_majeure') or r.get('version')}"
    tete = f"{r['id'][:26]:<26} {ver[:24]:<24} {r['region']:<14}"
    etat = r.get("etat")
    if etat == "support_etendu":
        cout = r.get("surcout_mensuel_usd") or r.get("surcout_mensuel_a_venir_usd")
        if cout:
            txt = f"support étendu       +{fourchette(cout)}/mois"
            if r.get("tarif_estime"):
                txt += " (estimation basse)"
        elif r.get("support_etendu_desactive"):
            txt = "fin de support passée, mise à jour forcée par AWS imminente"
        else:
            txt = "support étendu       surcoût non chiffré (voir rapport)"
        bloq = sum(i.get("statut") == "ERROR" for i in r.get("insights_mise_a_jour", []))
        if bloq:
            txt += f"  ⚠ {bloq} bloquant(s) avant la montée de version"
        return 0, -(cout or [0, 0])[1], f"  ✖ {tete} {txt}"
    if etat in ("fin_de_support", "fin_support_etendu_depassee"):
        return 1, 0, f"  ✖ {tete} fin de support dépassée, mise à jour forcée par AWS"
    if etat == "standard" and r.get("surcout_mensuel_a_venir_usd"):
        return 2, _days(r), (f"  ⏳ {tete} bascule dans {r['jours_avant_fin_standard']} j "
                             f"({r['fin_support_standard']})  +{fourchette(r['surcout_mensuel_a_venir_usd'])}/mois")
    if etat == "standard" and r.get("support_etendu_desactive") and _days(r) <= 180:
        return 2, _days(r), (f"  ⏳ {tete} mise à jour forcée par AWS dans {r['jours_avant_fin_standard']} j "
                             f"(support étendu désactivé)")
    if etat == "standard" and _days(r) <= 180:
        return 2, _days(r), f"  ⏳ {tete} fin de support dans {r['jours_avant_fin_standard']} j, pas de support étendu"
    if etat == "version_inconnue_du_jeu_de_donnees":
        return 4, 0, f"  ? {tete} version inconnue des données AWS"
    fin = r.get("fin_support_standard")
    return 3, 0, f"  ✔ {tete} à jour" + (f" (support standard jusqu'au {fin})" if fin else "")


def bloc(svc, report, regions, nb_lus):
    print(f"\n━━ {TITRES[svc]} ━━  {len(regions)} région(s) · {nb_lus} élément(s) lu(s)")
    print(f"   lecture seule : {LECTURES[svc]}")
    errs = [e for e in report["erreurs"] if e["service"] == svc]
    if svc == "lambda":
        groupes = [g for g in report["lambda"]]
        if not groupes:
            print("  ✔ aucune fonction Lambda sur un runtime géré")
        for g in groupes:
            n = len(g["fonctions"])
            if g.get("etat") == "deprecie":
                print(f"  ✖ {g['runtime']:<14} {g['region']:<14} {n} fonction(s) sans correctifs de sécurité, "
                      f"mises à jour bloquées le {g.get('blocage_mise_a_jour')}")
            elif g.get("a_signaler"):
                print(f"  ⏳ {g['runtime']:<14} {g['region']:<14} {n} fonction(s), fin de support le "
                      f"{g.get('fin_support_standard')}")
        ok = sum(len(g["fonctions"]) for g in groupes if not g.get("a_signaler"))
        if ok:
            print(f"  ✔ {ok} autre(s) fonction(s) sur un runtime à jour")
    else:
        rs = [r for r in report["ressources"] if r.get("scan") == svc]
        if not rs and not errs:
            print("  ✔ aucune ressource dans les régions scannées")
        lignes = sorted(ligne(r) for r in rs)
        ok = [l for l in lignes if l[0] == 3]
        for l in [l for l in lignes if l[0] != 3] + ok[:3]:
            print(l[2])
        if len(ok) > 3:
            print(f"  ✔ … et {len(ok) - 3} autre(s) ressource(s) à jour")
        cur = [sum((r.get("surcout_mensuel_usd") or [0, 0])[i] for r in rs) for i in (0, 1)]
        soon = [sum((r.get("surcout_mensuel_a_venir_usd") or [0, 0])[i] for r in rs) for i in (0, 1)]
        if cur[1]:
            print(f"  → {TITRES[svc]} : +{fourchette(cur)} par mois aujourd'hui")
        if soon[1]:
            print(f"  → et +{fourchette(soon)} par mois à venir")
    for e in errs:
        print(f"  ⚠ {e['region']} : lecture refusée ({e['erreur'][:90]})")


# --------------------------------------------------------------------------- programme principal

def main(argv=None):
    ap = argparse.ArgumentParser(description="Audit en lecture seule du support étendu AWS.")
    ap.add_argument("--profile", help="profil AWS CLI à utiliser (idéalement en lecture seule)")
    ap.add_argument("--regions", help="régions séparées par des virgules (défaut : toutes les régions actives)")
    ap.add_argument("--services", default=",".join(SERVICES), help=f"parmi {','.join(SERVICES)}")
    ap.add_argument("--horizon", type=int, default=180, help="jours à anticiper (défaut 180)")
    ap.add_argument("--out", help="fichier JSON de sortie (défaut : dossier temporaire du système)")
    ap.add_argument("--merge", action="store_true",
                    help="complète le JSON existant au lieu de le remplacer (scan service par service)")
    ap.add_argument("--data-dir", help="dossier contenant eol.json et pricing.json (mode hors ligne)")
    ap.add_argument("--no-insights", action="store_true", help="ne pas lire les insights EKS")
    ap.add_argument("--demo", action="store_true",
                    help="analyse un compte AWS fictif (aucun compte ni AWS CLI nécessaire)")
    ap.add_argument("--today", help=argparse.SUPPRESS)  # pour les tests
    ap.add_argument("--aws-bin", default=os.environ.get("AWS_SUPPORT_AUDIT_AWS_BIN", "aws"),
                    help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

    if a.demo:
        aws = DemoAws(os.path.join(HERE, "demo_account.json"))
    else:
        if not shutil.which(a.aws_bin) and not os.path.exists(a.aws_bin):
            sys.exit("AWS CLI introuvable. Installez AWS CLI v2 : https://aws.amazon.com/cli/ "
                     "(ou essayez d'abord avec --demo)")
        aws = Aws(a.profile, a.aws_bin)
    today = dt.date.fromisoformat(a.today) if a.today else dt.datetime.now(dt.timezone.utc).date()
    services = [s.strip() for s in a.services.split(",") if s.strip()]

    try:
        ident = aws.call("sts", "get-caller-identity")
    except AwsError as e:
        sys.exit(f"Impossible de s'authentifier auprès d'AWS : {e}")
    account = ident.get("Account")
    out = a.out or os.path.join(WORK_DIR, f"scan-{'demo' if a.demo else account}.json")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)

    prev = None
    if a.merge and os.path.exists(out):
        with open(out, encoding="utf-8") as f:
            prev = json.load(f)
        if prev.get("compte") != account or prev.get("date_reference") != today.isoformat():
            prev = None

    try:
        lc = Lifecycle(load_json("eol.json", EOL_URL, a.data_dir, allow_bundled=a.demo))
        pr = Pricing(load_json("pricing.json", PRICING_URL, a.data_dir, allow_bundled=a.demo))
    except Exception as e:  # noqa: BLE001
        sys.exit(f"Impossible de charger les jeux de données awslabs : {e}")

    if a.regions:
        regions = [r.strip() for r in a.regions.split(",") if r.strip()]
    elif prev:
        regions = prev["regions_scannees"]
    else:
        regions = [r["RegionName"] for r in
                   aws.call("ec2", "describe-regions", "us-east-1").get("Regions", [])]

    resources, lambdas, not_covered, errors = [], [], [], []

    def job(region, svc):
        if svc == "eks":
            return svc, region, scan_eks(aws, region, not a.no_insights)
        if svc == "rds":
            return svc, region, scan_rds(aws, region)
        if svc == "elasticache":
            return svc, region, scan_elasticache(aws, region)
        if svc == "opensearch":
            return svc, region, scan_opensearch(aws, region)
        if svc == "lambda":
            return svc, region, scan_lambda(aws, region)
        raise AwsError(f"service inconnu : {svc}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(job, r, s): (r, s) for r in regions for s in services}
        for f in concurrent.futures.as_completed(futs):
            r, s = futs[f]
            try:
                svc, region, data = f.result()
            except AwsError as e:
                errors.append({"region": r, "service": s, "erreur": str(e)})
                continue
            if svc == "rds":
                data, nc = data
                not_covered += nc
            for item in data:
                item["scan"] = svc
            if svc == "lambda":
                lambdas += data
            else:
                resources += data

    findings = [assess(r, lc, pr, today, a.horizon) for r in resources]
    for r in findings:
        r.pop("version_candidates", None)
    lambdas = [assess_lambda(g, lc, today, a.horizon) for g in lambdas]
    lus = {s: sum(x["scan"] == s for x in findings) + sum(len(g["fonctions"]) for g in lambdas if g["scan"] == s)
           for s in services}

    if prev:  # on garde les services scannés lors des étapes précédentes
        keep = lambda x: x.get("scan") not in services  # noqa: E731
        findings = [x for x in prev["ressources"] if keep(x)] + findings
        lambdas = [x for x in prev["lambda"] if keep(x)] + lambdas
        not_covered = ([x for x in prev["non_couvert"] if "rds" not in services] + not_covered)
        errors = [x for x in prev["erreurs"] if x.get("service") not in services] + errors
        services_done = [x for x in prev["services_scannes"] if x not in services] + services
    else:
        services_done = services

    def total(key):
        lo = sum(r[key][0] for r in findings if r.get(key))
        hi = sum(r[key][1] for r in findings if r.get(key))
        return [round(lo, 2), round(hi, 2)]

    cur = total("surcout_mensuel_usd")
    soon = total("surcout_mensuel_a_venir_usd")
    order = {"support_etendu": 0, "fin_support_etendu_depassee": 1, "fin_de_support": 2, "standard": 3}
    findings.sort(key=lambda r: (order.get(r.get("etat"), 9),
                                 -((r.get("surcout_mensuel_usd") or [0, 0])[1]),
                                 _days(r)))

    report = {
        "mode_demo": a.demo,
        "genere_le": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "date_reference": today.isoformat(),
        "compte": account,
        "identite": ident.get("Arn"),
        "regions_scannees": regions,
        "services_scannes": services_done,
        "horizon_jours": a.horizon,
        "heures_par_mois": HOURS_PER_MONTH,
        "jeux_de_donnees": {
            "dates": {"source": EOL_URL, **lc.meta},
            "tarifs": {"source": PRICING_URL, **pr.meta},
            "avertissement": ("Republication communautaire (awslabs) des données AWS, pas une API officielle. "
                              "Tarifs publics en USD, hors taxes, remises et prix négociés."),
        },
        "synthese": {
            "surcout_mensuel_actuel_usd": cur,
            "surcout_annuel_actuel_usd": [round(cur[0] * 12, 2), round(cur[1] * 12, 2)],
            "surcout_mensuel_a_venir_usd": soon,
            "ressources_en_support_etendu": sum(r.get("etat") == "support_etendu" for r in findings),
            "ressources_bientot_concernees": sum(
                r.get("etat") == "standard" and _days(r) <= a.horizon
                for r in findings),
            "ressources_analysees": len(findings),
            "runtimes_lambda_a_signaler": sum(bool(g.get("a_signaler")) for g in lambdas),
        },
        "ressources": findings,
        "lambda": sorted(lambdas, key=lambda g: (not g.get("a_signaler"), g["region"], g["runtime"])),
        "non_couvert": not_covered,
        "erreurs": errors,
    }
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    # ---- sortie lisible, pensée pour être lue dans le chat
    if not prev:
        mode = "  (MODE DÉMO : compte fictif, tarifs et dates réels)" if a.demo else ""
        print(f"Compte {account} · {len(regions)} région(s) · lecture seule{mode}")
    for svc in services:
        bloc(svc, report, regions, lus[svc])
    rest = [s for s in SERVICES if s not in services_done]
    print(f"\n💸 Compteur : {fourchette(cur)} par mois, soit {fourchette([cur[0] * 12, cur[1] * 12])} par an"
          + (f"  ·  à venir : +{fourchette(soon)}/mois" if soon[1] else ""))
    if rest:
        print(f"   Services restant à scanner : {', '.join(rest)}")
    print(f"Détail : {os.path.abspath(out)}")


if __name__ == "__main__":
    main()
