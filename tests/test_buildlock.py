import importlib.util, json, os, shutil, subprocess, sys, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("buildlock", os.path.join(HERE, "..", "buildlock.py"))
bl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bl)

NOSLEEP = lambda s: None
A, B = "alice", "bob"


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        bl.LOCKS = os.path.join(self.d, "locks")
        bl.MACHINES = (A, B)

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_claim_then_other_blocked(self):
        rc, _ = bl.claim("projects/api/x", A, "t", sleep=NOSLEEP)
        self.assertEqual(rc, 0)
        rc, b = bl.claim("projects/api/x", B, "t", sleep=NOSLEEP)
        self.assertEqual(rc, 3)
        self.assertEqual(b[0]["by"], A)

    def test_nested_areas_overlap(self):
        bl.claim("projects/api", B, "t", sleep=NOSLEEP)
        self.assertEqual(bl.claim("projects/api/a/b", A, "t", sleep=NOSLEEP)[0], 3)
        self.assertEqual(bl.claim("projects/ap", A, "t", sleep=NOSLEEP)[0], 0)  # prefix, not parent

    def test_same_machine_not_blocked(self):
        bl.claim("shared", A, "t", sleep=NOSLEEP)
        self.assertEqual(bl.claim("shared", A, "t2", sleep=NOSLEEP)[0], 0)

    def test_expired_claim_ignored(self):
        bl.claim("shared", B, "t", ttl_min=0, sleep=NOSLEEP)
        self.assertEqual(bl.claim("shared", A, "t", sleep=NOSLEEP)[0], 0)

    def test_race_earlier_wins_later_backs_off(self):
        # B's claim arrives during A's settle window, with an earlier timestamp
        def arrive(_):
            bl._write("shared", B, "m", 90, ts=time.time() - 10)
        rc, b = bl.claim("shared", A, "l", sleep=arrive)
        self.assertEqual(rc, 3)
        self.assertFalse(os.path.exists(os.path.join(bl.LOCKS, bl._fname("shared", A))))

    def test_race_later_competitor_loses(self):
        def arrive(_):
            bl._write("shared", B, "m", 90, ts=time.time() + 10)
        self.assertEqual(bl.claim("shared", A, "l", sleep=arrive)[0], 0)

    def test_tie_break_by_machine_order(self):
        t = time.time()
        a = {"ts": t, "by": A}; b = {"ts": t, "by": B}
        self.assertLess(bl._rank(a), bl._rank(b))

    def test_release_and_conflict_files_ignored(self):
        bl.claim("x", B, "t", sleep=NOSLEEP)
        bl.release("x", B)
        self.assertEqual(bl.blockers("x", A), [])
        os.makedirs(bl.LOCKS, exist_ok=True)
        with open(os.path.join(bl.LOCKS, "x__bob.sync-conflict-1.json"), "w") as f:
            f.write('{"area":"x","by":"bob","expires":9e12}')
        self.assertEqual(bl.blockers("x", A), [])

    def test_bad_area(self):
        for a in ("", "../etc", "a/../b"):
            with self.assertRaises(ValueError):
                bl._norm(a)

    def test_beat_keeps_ts_extends_expiry(self):
        bl.claim("x", B, "t", ttl_min=1, sleep=NOSLEEP)
        c0 = bl._load_all()[0]
        bl.beat("x", B, ttl_min=60)
        c1 = bl._load_all()[0]
        self.assertEqual(c0["ts"], c1["ts"])
        self.assertGreater(c1["expires"], c0["expires"])

    def test_cli_check_exit_codes(self):
        bl.claim("y", A, "t", sleep=NOSLEEP)
        self.assertEqual(bl.main(["check", "y", "--by", B]), 3)
        self.assertEqual(bl.main(["check", "y", "--by", A]), 0)
        self.assertEqual(bl.main(["check", "z", "--by", B]), 0)

    def test_claim_file_has_no_hostname_field(self):
        bl.claim("x", A, "t", sleep=NOSLEEP)
        with open(os.path.join(bl.LOCKS, bl._fname("x", A))) as f:
            data = json.load(f)
        self.assertEqual(set(data), {"area", "by", "task", "ts", "beat", "expires"})
        self.assertNotIn("host", data)

    def test_machine_names_come_from_config(self):
        rc = bl.main(["check", "x", "--by", "carol", "--machines", "carol,dave", "--dir", bl.LOCKS])
        self.assertEqual(rc, 0)
        self.assertEqual(bl.MACHINES, ("carol", "dave"))
        # a name outside the configured list is rejected
        self.assertEqual(bl.main(["check", "x", "--by", A, "--dir", bl.LOCKS]), 2)

    def test_machines_parse_rules(self):
        self.assertEqual(bl._parse_machines("a, b ,c"), ("a", "b", "c"))
        for bad in ("a", "a,a", "a,b/c", ""):
            with self.assertRaises(ValueError):
                bl._parse_machines(bad)

    def test_dir_option_sets_lock_dir(self):
        target = os.path.join(self.d, "elsewhere")
        bl.main(["claim", "x", "--by", A, "--task", "t", "--settle", "0", "--dir", target])
        self.assertTrue(os.path.isfile(os.path.join(target, bl._fname("x", A))))

    def test_release_never_deletes_other_machines_file(self):
        bl.claim("x", A, "t", sleep=NOSLEEP)
        bl._write("x", B, "t", 90)
        bl.release("x", A)
        self.assertFalse(os.path.exists(os.path.join(bl.LOCKS, bl._fname("x", A))))
        self.assertTrue(os.path.exists(os.path.join(bl.LOCKS, bl._fname("x", B))))

    def test_ttl_is_in_minutes(self):
        c = bl._write("x", A, "t", 7)
        self.assertAlmostEqual(c["expires"] - c["beat"], 7 * 60, places=3)

    def test_bad_env_machines_exits_2(self):
        old = bl._ENV_ERROR
        bl._ENV_ERROR = "BUILDLOCK_MACHINES: need at least two distinct machine names"
        try:
            self.assertEqual(bl.main(["status", "--dir", bl.LOCKS]), 2)
            # an explicit --machines overrides the bad env value
            self.assertEqual(bl.main(["status", "--machines", "a,b", "--dir", bl.LOCKS]), 0)
        finally:
            bl._ENV_ERROR = old

    def test_bad_env_value_does_not_crash_import(self):
        import subprocess
        env = dict(os.environ, BUILDLOCK_MACHINES="solo")
        r = subprocess.run([sys.executable, "-I", "-B", os.path.join(HERE, "..", "buildlock.py"), "status"],
                           env=env, cwd=self.d, capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("BUILDLOCK_MACHINES", r.stderr)


@unittest.skipIf(sys.platform.startswith("win") or not shutil.which("sh"), "POSIX sh required")
class DemoScript(unittest.TestCase):
    def test_demo_end_to_end(self):
        env = dict(os.environ, PYTHON=sys.executable)
        r = subprocess.run(["sh", os.path.join(HERE, "..", "examples", "demo.sh")],
                           capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for want in ("alice claims projects/api: exit 0 (expected 0)",
                     "bob tries the same area: exit 3 (expected 3)",
                     "alice releases: exit 0 (expected 0)",
                     "bob claims: exit 0 (expected 0)",
                     "DEMO OK"):
            self.assertIn(want, r.stdout)



if __name__ == "__main__":
    unittest.main()
