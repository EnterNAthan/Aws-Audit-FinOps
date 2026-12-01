"""Tests : python3 -m unittest discover -s tests  (depuis la racine du dépôt)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "skills", "aws-support-audit", "scripts", "scan.py")
sys.path.insert(0, os.path.dirname(SCRIPT))
import scan  # noqa: E402


class ReadOnlyGuard(unittest.TestCase):
    def test_refuse_les_operations_d_ecriture(self):
        aws = scan.Aws(binary=os.path.join(HERE, "fake_aws.py"))
        for op in ("delete-cluster", "update-cluster-version", "modify-db-instance", "create-cluster"):
            with self.assertRaises(scan.AwsError):
                aws.call("eks", op, "eu-west-3")


class FakeAccount(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        out = os.path.join(cls.tmp, "scan.json")
        log = os.path.join(cls.tmp, "calls.log")
        env = dict(os.environ, FAKE_AWS_LOG=log)
        subprocess.run([sys.executable, SCRIPT, "--aws-bin", os.path.join(HERE, "fake_aws.py"),
                        "--data-dir", os.path.join(HERE, "data"), "--today", "2026-12-01",
                        "--out", out], check=True, env=env, capture_output=True)
        cls.report = json.load(open(out, encoding="utf-8"))
        cls.calls = open(log).read().split("\n")
        cls.by_id = {r["id"]: r for r in cls.report["ressources"]}

    def test_seulement_des_appels_en_lecture(self):
        for c in filter(None, self.calls):
            self.assertTrue(c.split()[1].startswith(("describe-", "list-", "get-")), c)

    def test_mysql_multi_az(self):
        # 4 vCPU x 2 (Multi-AZ) x 0,118 $ x 730 h
        self.assertEqual(self.by_id["prod-mysql"]["surcout_mensuel_usd"], [689.12, 689.12])

    def test_eks(self):
        self.assertEqual(self.by_id["prod"]["surcout_mensuel_usd"], [365.0, 365.0])
        self.assertEqual(self.by_id["staging"]["surcout_mensuel_a_venir_usd"], [365.0, 365.0])
        self.assertIsNone(self.by_id["dev"]["surcout_mensuel_a_venir_usd"])  # politique STANDARD

    def test_aurora_serverless_fourchette(self):
        r = self.by_id["aurora-sls-1"]
        self.assertEqual(r["surcout_mensuel_usd"], [36.5, 584.0])
        self.assertIn("tarif_estime", r)

    def test_redis_documentdb_opensearch(self):
        self.assertEqual(self.by_id["sessions-001"]["surcout_mensuel_usd"], [140.16, 140.16])
        self.assertEqual(self.by_id["docs-1"]["surcout_mensuel_usd"], [186.88, 186.88])
        self.assertIsNone(self.by_id["logs"]["surcout_mensuel_usd"])
        self.assertIn("prix à la demande", self.by_id["logs"]["note_tarif"])

    def test_non_couverts_et_erreurs(self):
        self.assertEqual(self.report["non_couvert"][0]["id"], "erp-sql")
        self.assertEqual(len(self.report["erreurs"]), 1)

    def test_lambda(self):
        rt = {g["runtime"]: g for g in self.report["lambda"]}
        self.assertEqual(rt["python3.9"]["etat"], "deprecie")
        self.assertFalse(rt["python3.12"]["a_signaler"])


class Demo(unittest.TestCase):
    def test_mode_demo(self):
        out = os.path.join(tempfile.mkdtemp(), "demo.json")
        subprocess.run([sys.executable, SCRIPT, "--demo", "--data-dir", os.path.join(HERE, "data"),
                        "--today", "2026-12-01", "--out", out], check=True, capture_output=True)
        r = json.load(open(out, encoding="utf-8"))
        self.assertTrue(r["mode_demo"])
        self.assertEqual(r["synthese"]["surcout_mensuel_actuel_usd"], [7048.15, 8019.05])
        self.assertEqual(r["synthese"]["ressources_en_support_etendu"], 17)

    def test_scan_par_etapes_donne_le_meme_total(self):
        out = os.path.join(tempfile.mkdtemp(), "etapes.json")
        base = [sys.executable, SCRIPT, "--demo", "--data-dir", os.path.join(HERE, "data"),
                "--today", "2026-12-01", "--out", out]
        for i, svc in enumerate(("rds", "eks", "elasticache", "opensearch", "lambda")):
            cmd = base + ["--services", svc] + (["--merge"] if i else [])
            res = subprocess.run(cmd, check=True, capture_output=True, text=True, encoding="utf-8")
            self.assertIn("Compteur", res.stdout)
        r = json.load(open(out, encoding="utf-8"))
        self.assertEqual(r["synthese"]["surcout_mensuel_actuel_usd"], [7048.15, 8019.05])
        self.assertEqual(len(r["services_scannes"]), 5)

    def test_demo_refuse_aussi_l_ecriture(self):
        aws = scan.DemoAws(os.path.join(os.path.dirname(SCRIPT), "demo_account.json"))
        with self.assertRaises(scan.AwsError):
            aws.call("rds", "delete-db-instance", "eu-west-3")


if __name__ == "__main__":
    unittest.main()
