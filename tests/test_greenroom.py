"""greenroom tests. Every test runs against a throwaway CLAUDE_CONFIG_DIR. Run: python -m unittest discover tests"""
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import greenroom as gr  # noqa: E402
import install  # noqa: E402


def skill(base: Path, folder: str, desc: str, name: str | None = None, dmi: bool = False) -> None:
    d = base / "skills" / folder
    d.mkdir(parents=True, exist_ok=True)
    extra = "disable-model-invocation: true\n" if dmi else ""
    (d / "SKILL.md").write_text(f"---\nname: {name or folder}\ndescription: {desc}\n{extra}---\nbody\n", encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.tmp)
        (self.tmp / "greenroom").mkdir()
        shutil.copy(ROOT / "registry.example.json", self.tmp / "greenroom" / "registry.json")
        (self.tmp / "settings.json").write_text(json.dumps({"skillOverrides": {}}), encoding="utf-8")

    def tearDown(self):
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def overrides(self):
        return json.loads((self.tmp / "settings.json").read_text(encoding="utf-8")).get("skillOverrides", {})

    def registry(self):
        return json.loads((self.tmp / "greenroom" / "registry.json").read_text(encoding="utf-8"))

    def family(self, fid):
        return next(f for f in self.registry()["families"] if f["id"] == fid)

    def cli(self, args, stdin=""):
        """(exit code, stdout) of `greenroom.py <args>`; stdin is a str, or a dict sent as JSON."""
        out = io.StringIO()
        old = sys.stdin
        sys.stdin = io.StringIO(stdin if isinstance(stdin, str) else json.dumps(stdin))
        try:
            with redirect_stdout(out):
                code = gr.main(["greenroom.py", *args])
        finally:
            sys.stdin = old
        return code, out.getvalue()


class TestSync(Base):
    def test_new_skill_is_classified_hidden_and_listed_in_generated_gate(self):
        skill(self.tmp, "gsap-scroll", "Build GSAP scroll animations with ScrollTrigger and spring easing.")
        notes = gr.sync()
        self.assertIn("gsap-scroll", self.family("motion")["skills"])
        self.assertEqual(self.overrides()["gsap-scroll"], "user-invocable-only")
        gate = (self.tmp / "skills" / "gate-motion" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("`gsap-scroll`", gate)
        self.assertIn("name: gate-motion", gate)
        self.assertTrue(any(n.startswith("new -> motion") for n in notes))

    def test_never_off_preexisting_off_becomes_hide_and_check_flags_off(self):
        skill(self.tmp, "prisma-cli", "Prisma ORM CLI: migrate, generate, database schema and query reference.")
        (self.tmp / "settings.json").write_text(json.dumps({"skillOverrides": {"prisma-cli": "off", "other": "off"}}), encoding="utf-8")
        gr.sync()
        ov = self.overrides()
        self.assertNotIn("off", ov.values())
        self.assertEqual(ov["prisma-cli"], "user-invocable-only")
        # check() flags an "off" written behind greenroom's back
        (self.tmp / "settings.json").write_text(json.dumps({"skillOverrides": {**ov, "x": "off"}}), encoding="utf-8")
        problems, _ = gr.check()
        self.assertTrue(any("'off'" in p for p in problems))

    def test_keep_visible_is_never_hidden_and_its_override_is_removed(self):
        skill(self.tmp, "my-workflow", "Debug and review code with a git commit workflow for agent planning.")
        reg = self.registry()
        reg["keep_visible"] = ["my-workflow"]
        (self.tmp / "greenroom" / "registry.json").write_text(json.dumps(reg), encoding="utf-8")
        (self.tmp / "settings.json").write_text(json.dumps({"skillOverrides": {"my-workflow": "off"}}), encoding="utf-8")
        gr.sync()
        self.assertNotIn("my-workflow", self.overrides())

    def test_keep_visible_with_two_names_is_unhidden_under_both(self):
        skill(self.tmp, "kv-dir", "Debug and review code with a git commit workflow for agent planning.", name="kv-name")
        reg = self.registry()
        reg["keep_visible"] = ["kv-dir"]
        (self.tmp / "greenroom" / "registry.json").write_text(json.dumps(reg), encoding="utf-8")
        hide = "user-invocable-only"
        (self.tmp / "settings.json").write_text(json.dumps({"skillOverrides": {"kv-dir": hide, "kv-name": hide}}), encoding="utf-8")
        gr.sync()
        self.assertNotIn("kv-dir", self.overrides())
        self.assertNotIn("kv-name", self.overrides())

    def test_folder_name_that_is_another_skills_name_is_not_used_as_a_key(self):
        # Folder a-dir holds a skill named a-tool; another skill, kept visible, is named a-dir. Hiding the first one
        # under its folder name too would hide the second, and keep_visible would fight the family on every sync.
        skill(self.tmp, "a-dir", "Build GSAP scroll animations with ScrollTrigger and spring easing.", name="a-tool")
        skill(self.tmp, "a-tool-x", "x", name="a-dir")
        reg = self.registry()
        reg["keep_visible"] = ["a-tool-x"]
        (self.tmp / "greenroom" / "registry.json").write_text(json.dumps(reg), encoding="utf-8")
        notes = gr.sync()
        ov = self.overrides()
        self.assertEqual(ov.get("a-tool"), "user-invocable-only")
        self.assertNotIn("a-dir", ov)
        self.assertTrue(any("a-dir" in n and "clash" in n for n in notes))
        inv = gr.inventory()
        self.assertEqual(gr.names_of(inv["a-dir"], inv), ["a-tool"])
        self.assertEqual(gr.state_of(inv["a-dir"], ov, inv), "user-invocable-only")
        self.assertEqual(gr.sync(), [])  # stable: nothing flips back and forth

    def test_deleted_skill_is_pruned_from_registry(self):
        skill(self.tmp, "vitest-patterns", "Vitest and Jest test patterns, flaky test fixes, e2e with Playwright.")
        gr.sync()
        self.assertIn("vitest-patterns", self.family("testing")["skills"])
        shutil.rmtree(self.tmp / "skills" / "vitest-patterns")
        notes = gr.sync()
        self.assertNotIn("vitest-patterns", self.family("testing")["skills"])
        self.assertTrue(any(n.startswith("removed from testing") for n in notes))

    def test_ambiguous_skill_goes_to_pending_hidden_behind_the_other_gate(self):
        skill(self.tmp, "weather", "Tells the weather forecast.")
        notes = gr.sync()
        self.assertEqual(self.registry()["pending"], ["weather"])  # the other gate itself is never classified
        self.assertEqual(self.overrides()["weather"], "user-invocable-only")
        gate = (self.tmp / "skills" / "gate-other" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("`weather`", gate)
        self.assertNotIn("gate-other", self.overrides())
        self.assertEqual(gr.check(), ([], []))
        self.assertIn("`gate-other`", gr.session_text(self.tmp, notes))
        self.assertEqual(gr.sync(), [])

    def test_slash_only_skill_with_no_family_is_not_pending(self):
        skill(self.tmp, "weather", "Tells the weather forecast.", dmi=True)
        gr.sync()
        self.assertEqual(self.registry()["pending"], [])
        self.assertFalse((self.tmp / "skills" / "gate-other").exists())

    def test_other_gate_is_deleted_when_nothing_is_pending(self):
        skill(self.tmp, "weather", "Tells the weather forecast.")
        gr.sync()
        shutil.rmtree(self.tmp / "skills" / "weather")
        gr.sync()
        self.assertFalse((self.tmp / "skills" / "gate-other").exists())
        self.assertNotIn("gate-other", gr.session_text(self.tmp, []))

    def test_skill_with_disable_model_invocation_is_left_alone(self):
        skill(self.tmp, "manual-anim", "GSAP animation scroll motion helper.", dmi=True)
        gr.sync()
        self.assertNotIn("manual-anim", self.overrides())

    def test_override_covers_frontmatter_name_and_folder_when_they_differ(self):
        # Claude Code also answers to the folder name; hiding only the frontmatter name leaked these skills.
        skill(self.tmp, "folder-x", "GSAP scroll animation motion.", name="Pretty Name")
        gr.sync()
        self.assertEqual(self.overrides().get("Pretty Name"), "user-invocable-only")
        self.assertEqual(self.overrides().get("folder-x"), "user-invocable-only")

    def test_skill_hidden_under_one_key_only_counts_as_visible_and_sync_completes_it(self):
        skill(self.tmp, "folder-x", "GSAP scroll animation motion.", name="Pretty Name")
        gr.sync()
        s = json.loads((self.tmp / "settings.json").read_text(encoding="utf-8"))
        del s["skillOverrides"]["folder-x"]  # the state an older greenroom left behind
        (self.tmp / "settings.json").write_text(json.dumps(s), encoding="utf-8")
        fm = gr.inventory()["folder-x"]
        self.assertEqual(gr.state_of(fm, s["skillOverrides"]), "on")
        gr.sync()
        self.assertEqual(self.overrides().get("folder-x"), "user-invocable-only")

    def test_gate_hidden_under_its_folder_name_is_a_problem(self):
        skill(self.tmp, "gate-dir", "Gate.", name="gate-motion")
        self.assertEqual(gr.names_of(gr.inventory()["gate-dir"]), ["gate-motion", "gate-dir"])
        self.assertEqual(gr.state_of(gr.inventory()["gate-dir"], {"gate-dir": "user-invocable-only"}), "on")
        self.assertTrue(gr.hidden_anywhere(gr.inventory()["gate-dir"], {"gate-dir": "user-invocable-only"}))

    def test_close_race_is_flagged_in_the_sync_note(self):
        # motion: gsap, scroll, animat = 3; design: ui, layout = 2
        skill(self.tmp, "gsap-ui", "GSAP scroll animations for ui layout.")
        notes = gr.sync()
        self.assertIn("new -> motion (close: design): gsap-ui", notes)
        self.assertIn("gsap-ui", self.family("motion")["skills"])
        self.assertNotIn("gsap-ui", self.family("design")["skills"])

    def test_clear_win_has_no_close_note(self):
        skill(self.tmp, "gsap-scroll", "Build GSAP scroll animations with ScrollTrigger and spring easing.")
        self.assertIn("new -> motion: gsap-scroll", gr.sync())

    def test_sync_is_idempotent(self):
        skill(self.tmp, "gsap-scroll", "Build GSAP scroll animations with ScrollTrigger and spring easing.")
        gr.sync()
        self.assertEqual(gr.sync(), [])


class TestClassify(unittest.TestCase):
    REG = {"families": [
        {"id": "a", "keywords": ["orm", "ui", "gsap", "scroll", "animat", "easing", "three"]},
        {"id": "b", "keywords": ["performance", "latency", "react", "hooks"]},
    ]}

    def classify(self, folder, desc):
        return gr.classify({"name": folder, "desc": desc, "path": Path(folder) / "SKILL.md"}, self.REG)

    def test_keywords_match_whole_words_not_substrings(self):
        # substring matching found "orm" in performance/platforms and "ui" in build/guide: a 2-2 tie
        self.assertEqual(self.classify("tuner", "Performance tuning: build latency guide for platforms."), "b")

    def test_stems_and_common_suffixes_still_match(self):
        self.assertEqual(self.classify("x", "Animations with spring easing."), "a")
        self.assertEqual(self.classify("threejs-lights", "Lighting with scroll."), "a")

    def test_tie_is_broken_by_hits_in_the_name(self):
        self.assertEqual(self.classify("gsap-scroll-kit", "Use with React hooks."), "a")

    def test_tie_with_no_name_winner_is_none(self):
        self.assertIsNone(self.classify("kit", "GSAP scroll with React hooks."))

    def test_single_hit_is_not_enough(self):
        self.assertIsNone(self.classify("kit", "Uses GSAP."))

    def detail(self, folder, desc):
        return gr.classify_detail({"name": folder, "desc": desc, "path": Path(folder) / "SKILL.md"}, self.REG)

    def test_detail_names_the_runner_up_when_it_trails_by_one(self):
        # a: gsap, scroll, animat = 3; b: react, hooks = 2
        self.assertEqual(self.detail("x", "GSAP scroll animations for React hooks."), ("a", ["b"]))

    def test_detail_names_the_loser_of_a_tie_broken_by_the_name(self):
        self.assertEqual(self.detail("gsap-scroll-kit", "Use with React hooks."), ("a", ["b"]))

    def test_detail_has_no_runner_up_when_the_winner_leads_by_two_or_more(self):
        self.assertEqual(self.detail("x", "GSAP scroll animations with easing."), ("a", []))
        self.assertEqual(self.detail("x", "GSAP scroll animations with easing. React."), ("a", []))

    def test_detail_of_an_unclassified_skill_is_none_and_empty(self):
        self.assertEqual(self.detail("kit", "Uses GSAP."), (None, []))
        self.assertEqual(self.detail("kit", "GSAP scroll with React hooks."), (None, []))


class TestManualGate(Base):
    def setUp(self):
        super().setUp()
        reg = self.registry()
        fam = next(f for f in reg["families"] if f["id"] == "motion")
        fam["manual"] = True
        fam["skills"] = ["known-anim"]
        (self.tmp / "greenroom" / "registry.json").write_text(json.dumps(reg), encoding="utf-8")
        skill(self.tmp, "gate-motion", "Hand-written motion gate.")
        (self.tmp / "skills" / "gate-motion" / "SKILL.md").write_text(
            "---\nname: gate-motion\ndescription: hand written\n---\nRead `known-anim` first.\n", encoding="utf-8")
        skill(self.tmp, "known-anim", "GSAP scroll animation motion.")

    def test_hand_written_gate_is_not_overwritten_and_new_skills_go_to_appendix(self):
        skill(self.tmp, "lottie-maker", "Create Lottie animation JSON with keyframe motion.")
        gr.sync()
        gate = (self.tmp / "skills" / "gate-motion" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("hand written", gate)
        appendix = (self.tmp / "skills" / "gate-motion" / "references" / "skills-added.md").read_text(encoding="utf-8")
        self.assertIn("`lottie-maker`", appendix)
        self.assertNotIn("`known-anim`", appendix)
        problems, orphans = gr.check()
        self.assertEqual((problems, orphans), ([], []))


class TestCheck(Base):
    def test_hidden_skill_without_family_is_an_orphan(self):
        skill(self.tmp, "lonely", "Nothing to match here.", dmi=True)  # dmi: sync leaves it out of every gate
        gr.sync()
        skill(self.tmp, "lonely", "Nothing to match here.")  # now hidden by hand, behind greenroom's back
        (self.tmp / "settings.json").write_text(json.dumps({"skillOverrides": {**self.overrides(), "lonely": "user-invocable-only"}}), encoding="utf-8")
        _, orphans = gr.check()
        self.assertEqual(orphans, ["lonely"])

    def test_hidden_gate_is_a_problem(self):
        skill(self.tmp, "gsap-scroll", "Build GSAP scroll animations with ScrollTrigger and spring easing.")
        gr.sync()
        (self.tmp / "settings.json").write_text(json.dumps({"skillOverrides": {**self.overrides(), "gate-motion": "user-invocable-only"}}), encoding="utf-8")
        problems, _ = gr.check()
        self.assertTrue(any("gate is hidden" in p for p in problems))
        gr.sync()  # sync makes the gate visible again
        self.assertNotIn("gate-motion", self.overrides())


class TestCheckConnectors(Base):
    def run_check(self, conns):
        reg = self.registry()
        reg["connectors"] = conns
        (self.tmp / "greenroom" / "registry.json").write_text(json.dumps(reg), encoding="utf-8")
        return gr.check()[0]

    def test_example_connectors_are_clean(self):
        self.assertEqual([p for p in self.run_check(self.registry()["connectors"]) if "connector" in p], [])

    def test_bad_gate(self):
        probs = self.run_check([{"name": "Neon", "gate": "nope", "route": "toggle", "ids": []}])
        self.assertTrue(any("Neon" in p and "gate" in p for p in probs))

    def test_bad_route(self):
        probs = self.run_check([{"name": "Neon", "gate": "gate-data", "route": "wat", "ids": []}])
        self.assertTrue(any("Neon" in p and "route" in p for p in probs))

    def test_cli_route_without_cli(self):
        probs = self.run_check([{"name": "Neon", "gate": "gate-data", "route": "cli", "ids": []}])
        self.assertTrue(any("Neon" in p and "cli" in p for p in probs))

    def test_missing_gate_is_allowed(self):
        probs = self.run_check([{"name": "Neon", "route": "toggle", "ids": []}])
        self.assertEqual([p for p in probs if "connector" in p], [])


class TestDoubled(Base):
    """A keep_visible skill that is also in a family costs context twice: in the listing and in its gate."""

    def setUp(self):
        super().setUp()
        skill(self.tmp, "gsap-scroll", "Build GSAP scroll animations with ScrollTrigger and spring easing.")
        skill(self.tmp, "manual-anim", "GSAP animation scroll motion helper.", dmi=True)
        reg = self.registry()
        reg["keep_visible"] = ["gsap-scroll", "manual-anim"]
        fam = next(f for f in reg["families"] if f["id"] == "motion")
        fam["skills"] = ["gsap-scroll", "manual-anim"]
        (self.tmp / "greenroom" / "registry.json").write_text(json.dumps(reg), encoding="utf-8")
        gr.sync()

    def test_doubled_lists_model_invocable_overlap_and_skips_slash_only(self):
        self.assertEqual(gr.doubled(self.registry(), gr.inventory()), [("gsap-scroll", "motion")])

    def test_status_and_session_map_report_it(self):
        _, out = self.cli(["status"])
        self.assertIn("gsap-scroll (motion)", out)
        self.assertNotIn("manual-anim (motion)", out)
        self.assertIn("gsap-scroll (motion)", gr.session_text(self.tmp, []))

    def test_doubled_is_advice_not_a_check_failure(self):
        self.assertEqual(gr.check(), ([], []))


class TestHooks(Base):
    def test_session_prints_map_and_detects_repo_stack(self):
        skill(self.tmp, "gsap-scroll", "Build GSAP scroll animations with ScrollTrigger and spring easing.")
        repo = self.tmp / "repo"
        repo.mkdir()
        (repo / "package.json").write_text(json.dumps({"dependencies": {"gsap": "3", "@playwright/test": "1"}}), encoding="utf-8")
        code, out = self.cli(["session"], {"cwd": str(repo)})
        self.assertEqual(code, 0)
        ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("SKILL MAP", ctx)
        self.assertIn("`gate-motion` (gsap)", ctx)
        self.assertIn("`gate-testing` (@playwright/test)", ctx)
        self.assertIn("new -> motion: gsap-scroll", ctx)

    def test_map_and_generated_gates_carry_the_same_skill_rules(self):
        skill(self.tmp, "gsap-scroll", "Build GSAP scroll animations with ScrollTrigger and spring easing.")
        _, out = self.cli(["session"], {"cwd": str(self.tmp)})
        ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn(gr.RULES_LINE, ctx.splitlines())  # one line, through the gate or not
        gate = (self.tmp / "skills" / "gate-motion" / "SKILL.md").read_text(encoding="utf-8")
        for i, rule in enumerate(gr.SKILL_RULES, 1):
            self.assertIn(f"{i}. {rule[0].upper() + rule[1:]}.", gate)

    def test_session_detects_cdn_libraries_in_single_file_sites(self):
        repo = self.tmp / "site"
        (repo / "public").mkdir(parents=True)
        (repo / "public" / "index.html").write_text('<script src="https://cdn.jsdelivr.net/npm/gsap@3.12.5/dist/gsap.min.js"></script>', encoding="utf-8")
        _, out = self.cli(["session"], {"cwd": str(repo)})
        self.assertIn("`gate-motion` (gsap)", json.loads(out)["hookSpecificOutput"]["additionalContext"])

    def test_suggestion_only_in_git_repos_missing_the_files(self):
        reg = self.registry()
        reg["suggestions"] = [{"when_missing": ["README.md", "docs/adr"], "skill": "repo-baseline"}]
        (self.tmp / "greenroom" / "registry.json").write_text(json.dumps(reg), encoding="utf-8")
        repo = self.tmp / "r"
        (repo / ".git").mkdir(parents=True)
        ctx = lambda: json.loads(self.cli(["session"], {"cwd": str(repo)})[1])["hookSpecificOutput"]["additionalContext"]
        self.assertIn("missing README.md, docs/adr: suggest `repo-baseline`", ctx())
        (repo / "README.md").write_text("x", encoding="utf-8")
        (repo / "docs" / "adr").mkdir(parents=True)
        self.assertNotIn("repo-baseline", ctx())
        shutil.rmtree(repo / ".git")
        (repo / "README.md").unlink()
        self.assertNotIn("repo-baseline", ctx())  # not a git repo: no suggestion

    def test_posttool_only_reacts_to_install_commands(self):
        skill(self.tmp, "gsap-scroll", "Build GSAP scroll animations with ScrollTrigger and spring easing.")
        _, out = self.cli(["posttool"], {"tool_input": {"command": "npm test"}})
        self.assertEqual(out, "")
        self.assertNotIn("gsap-scroll", self.overrides())
        _, out = self.cli(["posttool"], {"tool_input": {"command": "npx skills add foo/bar -g -y"}})
        self.assertIn("new -> motion: gsap-scroll", out)
        self.assertEqual(self.overrides()["gsap-scroll"], "user-invocable-only")

    def test_install_regex(self):
        for cmd in ("npx skills add a/b", "npx -y skills remove x", "claude plugin install p@m", "npx skills update -g"):
            self.assertTrue(gr.INSTALL_RE.search(cmd), cmd)
        for cmd in ("npm run skills", "git add skills/", "ls skills"):
            self.assertFalse(gr.INSTALL_RE.search(cmd), cmd)


CONNECTORS = [
    {"name": "Neon", "gate": "datos-db", "route": "cli", "cli": "npx neonctl", "ids": ["neon-id-1"]},
    {"name": "Supabase", "gate": "datos-db", "route": "cli", "cli": "npx supabase", "ids": []},
    {"name": "Vercel", "gate": "infra-cloud", "route": "toggle", "ids": []},
    {"name": "Resend", "gate": "infra-cloud", "route": "toggle", "ids": []},
]
TOGGLE_TOOL = "mcp__ccd_connectors__set_session_connector_enabled"


def toggle(connector, enabled, session="s1", cwd="C:/repos/owl"):
    return {"tool_name": TOGGLE_TOOL, "session_id": session, "cwd": cwd,
            "tool_input": {"connector": connector, "enabled": enabled}}


class TestConnectorsText(unittest.TestCase):
    def test_both_routes(self):
        t = gr.connectors_text({"connectors": CONNECTORS})
        self.assertIn("Heavy claude.ai connectors stay OFF", t)
        self.assertIn("Neon, Supabase -> never turn them on", t)
        self.assertIn("`npx neonctl` via `datos-db`", t)
        self.assertIn("`npx supabase` via `datos-db`", t)
        self.assertIn("Vercel, Resend -> if a task needs one", t)
        self.assertIn("set_session_connector_enabled", t)
        self.assertEqual(len(t.splitlines()), 1)

    def test_only_cli_route(self):
        t = gr.connectors_text({"connectors": CONNECTORS[:2]})
        self.assertIn("never turn them on", t)
        self.assertNotIn("turn it off before the task ends", t)

    def test_only_toggle_route(self):
        t = gr.connectors_text({"connectors": CONNECTORS[2:]})
        self.assertNotIn("never turn them on", t)
        self.assertIn("turn it off before the task ends", t)

    def test_missing_gate_omits_via(self):
        t = gr.connectors_text({"connectors": [{"name": "Neon", "route": "cli", "cli": "npx neonctl", "ids": []}]})
        self.assertIn("`npx neonctl`", t)
        self.assertNotIn("via", t)
        self.assertNotIn("?", t)

    def test_empty_gives_no_line(self):
        self.assertEqual(gr.connectors_text({"connectors": []}), "")
        self.assertEqual(gr.connectors_text({}), "")


class TestRecordConnector(Base):
    def setUp(self):
        super().setUp()
        reg = self.registry()
        reg["connectors"] = CONNECTORS
        (self.tmp / "greenroom" / "registry.json").write_text(json.dumps(reg), encoding="utf-8")

    def on(self):
        return gr.read_json(gr.paths()["state"], {}).get("connectors_on", {})

    def test_on_by_name_case_insensitive(self):
        gr.record_connector(toggle("vercel", True))
        entry = self.on()["Vercel"]
        self.assertEqual((entry["session"], entry["cwd"]), ("s1", "C:/repos/owl"))
        self.assertTrue(entry["at"].endswith("Z"))

    def test_on_by_id(self):
        gr.record_connector(toggle("neon-id-1", True))
        self.assertIn("Neon", self.on())

    def test_off_pops(self):
        gr.record_connector(toggle("Vercel", True))
        gr.record_connector(toggle("VERCEL", False))
        self.assertEqual(self.on(), {})

    def test_unknown_name_kept_raw(self):
        gr.record_connector(toggle("Linear", True))
        self.assertIn("Linear", self.on())

    def test_other_state_keys_untouched(self):
        gr.write_json(gr.paths()["state"], {"managed_overrides": {"x": None}, "installed_at": "t"})
        gr.record_connector(toggle("Vercel", True))
        state = gr.read_json(gr.paths()["state"], {})
        self.assertEqual(state["managed_overrides"], {"x": None})
        self.assertEqual(state["installed_at"], "t")
        self.assertIn("Vercel", state["connectors_on"])

    def test_off_pops_raw_arg_key_case_insensitive(self):
        gr.write_json(gr.paths()["state"], {"connectors_on": {"linear": {"session": "s"}, "Vercel": {"session": "s"}}})
        gr.record_connector(toggle("LINEAR", False))
        gr.record_connector(toggle("vercel", False))
        self.assertEqual(self.on(), {})

    def test_on_unknown_overwrites_case_variant_key(self):
        gr.write_json(gr.paths()["state"], {"connectors_on": {"linear": {"session": "old"}}})
        gr.record_connector(toggle("Linear", True, session="new"))
        self.assertEqual(list(self.on()), ["linear"])
        self.assertEqual(self.on()["linear"]["session"], "new")

    def test_leak_same_session_recent_skipped_old_reported(self):
        from datetime import datetime, timezone, timedelta
        now = datetime(2026, 11, 30, 12, 0, 0, tzinfo=timezone.utc)

        def st(delta):
            return {"connectors_on": {"Vercel": {"session": "s1", "cwd": "C:/r/owl",
                                                 "at": (now - delta).strftime("%Y-%m-%dT%H:%M:%S.000Z")}}}
        self.assertEqual(gr.leak_lines(st(timedelta(hours=1)), "s1", now=now), [])
        self.assertEqual(len(gr.leak_lines(st(timedelta(hours=13)), "s1", now=now)), 1)
        self.assertEqual(len(gr.leak_lines(st(timedelta(hours=1)), "other", now=now)), 1)
        bad = {"connectors_on": {"Vercel": {"session": "s1", "at": "garbage"}}}
        self.assertEqual(len(gr.leak_lines(bad, "s1", now=now)), 1)

    def test_leak_line_mentions_connector_off(self):
        gr.record_connector(toggle("Vercel", True, session="old"))
        line = gr.leak_lines(gr.read_json(gr.paths()["state"], {}), "new")[0]
        self.assertIn('connector-off "Vercel"', line)
        self.assertIn(str(gr.paths()["data"] / "greenroom.py"), line)
        self.assertTrue(line.endswith("tell the user in one line."))

    def test_connector_off_command(self):
        gr.record_connector(toggle("Vercel", True))
        code, out = self.cli(["connector-off", "vercel"])
        self.assertEqual(code, 0)
        self.assertIn("Vercel", out)
        self.assertEqual(self.on(), {})
        code, out = self.cli(["connector-off", "vercel"])
        self.assertIn("not recorded", out)

    def test_connector_off_keeps_other_state(self):
        gr.write_json(gr.paths()["state"], {"managed_overrides": {"x": None}, "installed_at": "t",
                                            "connectors_on": {"Vercel": {}, "Neon": {}}})
        self.cli(["connector-off", "VERCEL"])
        state = gr.read_json(gr.paths()["state"], {})
        self.assertEqual(state["installed_at"], "t")
        self.assertEqual(list(state["connectors_on"]), ["Neon"])

    def test_build_keeps_keys_written_meanwhile(self):
        skill(self.tmp, "gsap-scroll", "Build GSAP scroll animations with ScrollTrigger and spring easing.")
        orig_read = gr.read_json
        state_path = gr.paths()["state"]
        first = []

        def reading(path, default):
            out = orig_read(path, default)
            if path == state_path and not first:
                first.append(1)  # another writer lands right after build() read the state
                gr.write_json(path, {"managed_overrides": {}, "connectors_on": {"Vercel": {"session": "z"}},
                                     "installed_at": "t"})
            return out
        gr.read_json = reading
        try:
            gr.sync()
        finally:
            gr.read_json = orig_read
        state = orig_read(state_path, {})
        self.assertIn("Vercel", state.get("connectors_on", {}))
        self.assertEqual(state.get("installed_at"), "t")
        self.assertTrue(state["managed_overrides"])

    def test_malformed_payload_does_not_raise(self):
        for payload in ({}, {"tool_input": None}, {"tool_input": {"connector": 5, "enabled": True}},
                        {"tool_input": "x"}, toggle(None, True), None):
            gr.record_connector(payload)
        self.assertEqual(self.on(), {})

    def test_posttool_prints_nothing_and_updates_state(self):
        _, out = self.cli(["posttool"], toggle("Resend", True))
        self.assertEqual(out, "")
        self.assertIn("Resend", self.on())
        _, out = self.cli(["posttool"], toggle("Resend", False))
        self.assertEqual(out, "")
        self.assertEqual(self.on(), {})

    def test_leak_line_for_other_session_only(self):
        gr.record_connector(toggle("Vercel", True, session="old"))
        mine = gr.session_text(self.tmp, [], "new")
        self.assertIn("LEAK: Vercel was turned on by an earlier session", mine)
        self.assertIn("repo owl", mine)
        self.assertNotIn("LEAK:", gr.session_text(self.tmp, [], "old"))

    def test_no_leak_line_when_empty(self):
        self.assertNotIn("LEAK:", gr.session_text(self.tmp, [], "new"))

    def test_session_hook_passes_session_id(self):
        gr.record_connector(toggle("Vercel", True, session="old"))
        _, out = self.cli(["session"], {"cwd": str(self.tmp), "session_id": "new"})
        self.assertIn("LEAK: Vercel", json.loads(out)["hookSpecificOutput"]["additionalContext"])

    def test_status_lists_connectors_on(self):
        gr.record_connector(toggle("Vercel", True))
        _, out = self.cli(["status"])
        self.assertIn("connector on: Vercel", out)


class TestInstallConnectors(Base):
    def args(self):
        import argparse
        return argparse.Namespace(registry=None, dry_run=False, yes=True, uninstall=False)

    def pt_groups(self):
        s = json.loads((self.tmp / "settings.json").read_text(encoding="utf-8"))
        return s["hooks"]["PostToolUse"]

    def test_fresh_install_has_new_matcher(self):
        with redirect_stdout(io.StringIO()):
            install.install(self.args())
        groups = self.pt_groups()
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["matcher"], "Bash|PowerShell|" + TOGGLE_TOOL)

    def test_reinstall_updates_old_matcher_in_place(self):
        s = {"skillOverrides": {}, "hooks": {"PostToolUse": [
            {"matcher": "Bash|PowerShell", "hooks": [{"type": "command", "command": install.hook_cmd("posttool"), "timeout": 30}]},
            {"matcher": "Write", "hooks": [{"type": "command", "command": "other-tool", "timeout": 5}]}]}}
        (self.tmp / "settings.json").write_text(json.dumps(s), encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            install.install(self.args())
        groups = self.pt_groups()
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0]["matcher"], "Bash|PowerShell|" + TOGGLE_TOOL)
        self.assertEqual(groups[1]["matcher"], "Write")

    def test_uninstall_still_removes_hook(self):
        with redirect_stdout(io.StringIO()):
            install.install(self.args())
            install.uninstall()
        self.assertEqual(self.pt_groups(), [])

    def test_registry_without_connectors_gets_them(self):
        reg = self.registry()
        reg.pop("connectors", None)
        reg["notes"] = ["mine"]
        (self.tmp / "greenroom" / "registry.json").write_text(json.dumps(reg), encoding="utf-8")
        buf = io.StringIO()
        with redirect_stdout(buf):
            install.install(self.args())
        example = json.loads((ROOT / "registry.example.json").read_text(encoding="utf-8"))
        new = self.registry()
        self.assertEqual(new["connectors"], example["connectors"])
        self.assertEqual(new["notes"], ["mine"])
        self.assertIn("connectors", buf.getvalue())

    def test_merge_translates_gate_to_users_family(self):
        reg = self.registry()
        reg.pop("connectors", None)
        for f in reg["families"]:
            if f["id"] == "data":
                f["gate"] = "my-data"
            if f["id"] == "infra":
                f["gate"] = "my-infra"
        (self.tmp / "greenroom" / "registry.json").write_text(json.dumps(reg), encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            install.install(self.args())
        by = {c["name"]: c for c in self.registry()["connectors"]}
        self.assertEqual(by["Neon"]["gate"], "my-data")
        self.assertEqual(by["Vercel"]["gate"], "my-infra")

    def test_merge_drops_gate_when_family_missing(self):
        reg = self.registry()
        reg.pop("connectors", None)
        reg["families"] = [f for f in reg["families"] if f["id"] != "data"]
        (self.tmp / "greenroom" / "registry.json").write_text(json.dumps(reg), encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            install.install(self.args())
        by = {c["name"]: c for c in self.registry()["connectors"]}
        self.assertIn("Neon", by)
        self.assertNotIn("gate", by["Neon"])
        self.assertEqual(by["Vercel"]["gate"], "gate-infra")

    def test_registry_with_connectors_untouched(self):
        reg = self.registry()
        reg["connectors"] = [{"name": "Mine", "gate": "g", "route": "toggle", "ids": []}]
        (self.tmp / "greenroom" / "registry.json").write_text(json.dumps(reg), encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            install.install(self.args())
        self.assertEqual(self.registry()["connectors"], reg["connectors"])


def jl(path: Path, *records) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")


def tool(ts, name, inp, entrypoint="cli"):
    return {"type": "assistant", "timestamp": ts, "entrypoint": entrypoint,
            "message": {"role": "assistant", "content": [{"type": "tool_use", "name": name, "input": inp}]}}


def user(ts, text, entrypoint="cli"):
    return {"type": "user", "timestamp": ts, "entrypoint": entrypoint, "message": {"role": "user", "content": text}}


MAP = {"type": "attachment", "timestamp": "2026-10-11T10:00:00.000Z", "entrypoint": "cli",
       "attachment": {"hookName": "SessionStart:startup", "hookEvent": "SessionStart",
                      "stdout": "SKILL MAP (greenroom) — 2 skills are hidden"}}


class TestUsage(Base):
    def setUp(self):
        super().setUp()
        skill(self.tmp, "gsap-scroll", "Build GSAP scroll animations with ScrollTrigger and spring easing.")
        skill(self.tmp, "lottie-maker", "Create Lottie animation JSON with keyframe motion.")
        skill(self.tmp, "prisma-cli", "Prisma ORM CLI: migrate, generate, database schema and query reference.")
        gr.sync()
        proj = self.tmp / "projects" / "C--repo"
        sk = str(self.tmp / "skills")
        # s1: map, enters gate-motion with Skill and reads gsap-scroll (Windows path); its subagent reads lottie-maker
        # (inside the gate the parent entered). Then enters gate-data by reading the gate's SKILL.md and reads prisma-cli.
        # Writing a file that mentions a SKILL.md path, or fetching a remote one, is no read.
        jl(proj / "s1.jsonl", MAP,
           tool("2026-10-11T10:01:00.000Z", "Skill", {"skill": "gate-motion"}),
           tool("2026-10-11T10:02:00.000Z", "Read", {"file_path": sk.replace("/", "\\") + "\\gsap-scroll\\SKILL.md"}),
           tool("2026-10-11T10:03:00.000Z", "Write", {"file_path": str(self.tmp / "handoff.md"), "content": sk + "/prisma-cli/SKILL.md"}),
           tool("2026-10-11T10:03:30.000Z", "Bash", {"command": "gh api repos/o/r/contents/skills/prisma-cli/SKILL.md"}),
           tool("2026-10-11T10:04:30.000Z", "Read", {"file_path": sk + "/gate-data/SKILL.md"}),
           tool("2026-10-11T10:05:00.000Z", "Read", {"file_path": sk + "/prisma-cli/SKILL.md"}))
        jl(proj / "s1" / "subagents" / "agent-a.jsonl",
           tool("2026-10-11T10:04:00.000Z", "Bash", {"command": f"cat {sk}/lottie-maker/SKILL.md"}))
        # s2: no map, reads prisma-cli entering no gate (the only read outside its gate), user types /prisma-cli,
        # enters gate-data (Skill, then its SKILL.md right after: one entry), then delegates lottie-maker to a subagent
        jl(proj / "s2.jsonl",
           tool("2026-10-12T09:00:00.000Z", "Read", {"file_path": sk + "/prisma-cli/SKILL.md"}),
           user("2026-10-12T09:01:00.000Z", "<command-message>prisma-cli</command-message>\n<command-name>/prisma-cli</command-name>"),
           tool("2026-10-12T09:02:00.000Z", "Skill", {"skill": "gate-data"}),
           tool("2026-10-12T09:02:30.000Z", "Read", {"file_path": sk + "/gate-data/SKILL.md"}),
           tool("2026-10-12T09:03:00.000Z", "Agent", {"prompt": f"Read {sk}/lottie-maker/SKILL.md and apply it"}))
        # sdk session: excluded from the denominator and from every count
        jl(proj / "s3.jsonl", tool("2026-10-12T09:00:00.000Z", "Skill", {"skill": "gate-motion"}, entrypoint="sdk-py"))
        # old session, before --since
        jl(proj / "s0.jsonl", tool("2026-10-01T09:00:00.000Z", "Skill", {"skill": "gate-motion"}))
        # started before --since and went on after it: could never have received the map, so it is not counted
        jl(proj / "s4.jsonl", user("2026-10-09T09:00:00.000Z", "hi"),
           tool("2026-10-11T09:00:00.000Z", "Skill", {"skill": "gate-motion"}),
           tool("2026-10-11T09:01:00.000Z", "Read", {"file_path": sk + "/prisma-cli/SKILL.md"}))

    def test_usage_counts_sessions_gates_reads_and_commands(self):
        r = gr.usage("2026-10-10")
        self.assertEqual(r["sessions"], {"interactive": 2, "with_map": 1, "non_interactive": {"sdk-py": 1}})
        self.assertEqual(r["gates"]["gate-motion"],
                         {"entries": 1, "via_skill": 1, "via_read": 0, "via_hidden_command": 0, "followed_by_read": 1})
        # s1 by reading the gate file (then prisma-cli); s2 by the user's /prisma-cli (hidden, data family),
        # with the Skill call and the gate file right after it folded into that one entry
        self.assertEqual(r["gates"]["gate-data"],
                         {"entries": 2, "via_skill": 0, "via_read": 1, "via_hidden_command": 1, "followed_by_read": 1})
        self.assertIn("gate-testing", r["gates_never_used"])
        self.assertNotIn("gate-motion", r["gates_never_used"])
        h = r["hidden_reads"]
        self.assertEqual((h["distinct"], h["total"], h["in_subagents"]), (3, 4, 1))  # Write, gh api, gate files: no reads
        self.assertEqual(h["delegated_to_subagent"], {"lottie-maker": 1})
        self.assertEqual(r["user_commands"], {"prisma-cli": 1})
        self.assertEqual(r["reads_outside_gate"], [
            {"skill": "prisma-cli", "family": "data", "gate": "gate-data", "subagent": False}])
        self.assertNotIn("motion", r["never_read"])

    def test_hidden_command_and_skill_load_enter_the_gate(self):
        sk = str(self.tmp / "skills")
        load = lambda ts, name: user(ts, [{"type": "text", "text": f"Base directory for this skill: {sk}\\{name}\n\n# body"}])
        jl(self.tmp / "projects" / "C--repo" / "s5.jsonl",
           # the user's /lottie-maker (hidden, motion family) enters gate-motion; its load is the same entry
           user("2026-10-13T09:00:00.000Z", "<command-message>lottie-maker</command-message>\n<command-name>/lottie-maker</command-name>"),
           load("2026-10-13T09:00:01.000Z", "lottie-maker"),
           tool("2026-10-13T09:01:00.000Z", "Read", {"file_path": sk + "/gsap-scroll/SKILL.md"}),
           # parallel Skill calls whose loads interleave: two entries, not four
           tool("2026-10-13T10:00:00.000Z", "Skill", {"skill": "gate-data"}),
           tool("2026-10-13T10:00:00.100Z", "Skill", {"skill": "gate-testing"}),
           load("2026-10-13T10:00:01.000Z", "gate-data"),
           load("2026-10-13T10:00:01.100Z", "gate-testing"),
           # a load with no call before it (e.g. the gate loaded on its own) is an entry too
           load("2026-10-13T11:00:00.000Z", "gate-infra"))
        r = gr.usage("2026-10-10")
        self.assertEqual(r["gates"]["gate-motion"]["entries"], 2)
        self.assertEqual(r["gates"]["gate-motion"]["via_hidden_command"], 1)
        self.assertEqual((r["gates"]["gate-data"]["entries"], r["gates"]["gate-testing"]["entries"]), (3, 1))
        self.assertEqual(r["gates"]["gate-infra"]["entries"], 1)
        self.assertEqual(r["user_commands"], {"lottie-maker": 1, "prisma-cli": 1})
        self.assertNotIn("gsap-scroll", [o["skill"] for o in r["reads_outside_gate"]])

    def test_hidden_command_typed_with_the_frontmatter_name_is_counted(self):
        # /anim-tool is the command of the skill in folder anim-dir: it counts under the folder and enters its gate
        skill(self.tmp, "anim-dir", "Create Lottie animation JSON with keyframe motion.", name="anim-tool")
        gr.sync()
        jl(self.tmp / "projects" / "C--repo" / "s6.jsonl",
           user("2026-10-14T09:00:00.000Z", "<command-message>anim-tool</command-message>\n<command-name>/anim-tool</command-name>"))
        r = gr.usage("2026-10-10")
        self.assertEqual(r["user_commands"].get("anim-dir"), 1)
        self.assertNotIn("anim-tool", r["user_commands"])
        self.assertEqual(r["gates"]["gate-motion"]["via_hidden_command"], 1)

    def test_skill_reads_only_count_local_reads(self):
        sk = str(self.tmp / "skills")
        rx = gr.local_skill_re()
        self.assertEqual(gr.skill_reads("Bash", {"command": f"head -50 {sk}/a-b/SKILL.md"}, rx), [("read", "a-b")])
        self.assertEqual(gr.skill_reads("PowerShell", {"command": f"Get-Content '{sk}\\a\\SKILL.md'"}, rx), [("read", "a")])
        self.assertEqual(gr.skill_reads("Bash", {"command": f"ls {sk}/a/SKILL.md"}, rx), [])  # not a read
        self.assertEqual(gr.skill_reads("Grep", {"path": f"{sk}/a/SKILL.md"}, rx), [])
        self.assertEqual(gr.skill_reads("Read", {"file_path": "/elsewhere/skills/a/SKILL.md"}, rx), [])

    def test_usage_all_includes_old_sessions(self):
        r = gr.usage(None, all_sessions=True)
        self.assertEqual(r["sessions"]["interactive"], 4)
        self.assertEqual(r["gates"]["gate-motion"]["entries"], 3)
        self.assertEqual((r["since"], r["since_source"]), (None, "--all"))

    def test_default_since_is_the_first_session_that_opened_with_the_map(self):
        # opened before the install, resumed after it: it got the map, but on resume, so it does not date the install
        resumed = dict(MAP, timestamp="2026-10-11T08:00:00.000Z",
                       attachment={"hookName": "SessionStart:resume", "hookEvent": "SessionStart",
                                   "stdout": "SKILL MAP (greenroom) — 2 skills are hidden"})
        jl(self.tmp / "projects" / "C--repo" / "s6.jsonl", user("2026-10-05T09:00:00.000Z", "hi"), resumed)
        r = gr.usage(None)
        self.assertEqual(r["since"], "2026-10-11T10:00:00.000Z")  # s1, the first one that opened with the map
        self.assertIn("first session that opened with the SKILL MAP (s1)", r["since_source"])
        self.assertEqual(r["sessions"], {"interactive": 2, "with_map": 1, "non_interactive": {"sdk-py": 1}})
        # with no map anywhere, the default falls back to every transcript and says so
        (self.tmp / "projects" / "C--repo" / "s1.jsonl").unlink()
        (self.tmp / "projects" / "C--repo" / "s6.jsonl").unlink()
        r = gr.usage(None)
        self.assertIsNone(r["since"])
        self.assertIn("no session got the SKILL MAP yet", r["since_source"])

    def test_session_hook_records_install_once_and_usage_uses_it(self):
        self.cli(["session"], {"cwd": str(self.tmp), "session_id": "s2"})
        state = json.loads((self.tmp / "greenroom" / "state.json").read_text(encoding="utf-8"))
        first = state["installed_at"]
        self.assertEqual(state["installed_session"], "s2")
        self.cli(["session"], {"cwd": str(self.tmp), "session_id": "s5"})
        state = json.loads((self.tmp / "greenroom" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual((state["installed_at"], state["installed_session"]), (first, "s2"))  # kept from the first time
        # the start is that session's first timestamp (it starts a moment before its hook runs), not the scan
        r = gr.usage(None)
        self.assertEqual(r["since"], "2026-10-12T09:00:00.000Z")
        self.assertIn("state.json installed_at (s2)", r["since_source"])
        self.assertEqual(r["sessions"]["interactive"], 1)

    def test_never_read_names_only_with_verbose(self):
        skill(self.tmp, "vitest-patterns", "Vitest and Jest test patterns, flaky test fixes, e2e with Playwright.")
        gr.sync()
        r = gr.usage("2026-10-10")
        self.assertIn("never read, by family (names with --verbose): testing 1", gr.usage_text(r))
        self.assertNotIn("vitest-patterns", gr.usage_text(r))
        self.assertIn("  testing (1): vitest-patterns", gr.usage_text(r, verbose=True))

    def test_usage_cli_text_and_json(self):
        code, out = self.cli(["usage", "--since", "2026-10-10"])
        self.assertEqual(code, 0)
        self.assertIn("2 interactive, 1 got the map (50%)", out)
        self.assertIn("sdk-py 1", out)
        self.assertEqual(json.loads(self.cli(["usage", "--json"])[1])["sessions"]["interactive"], 2)  # default: the install
        self.assertEqual(json.loads(self.cli(["usage", "--all", "--json"])[1])["sessions"]["interactive"], 4)
        with self.assertRaises(SystemExit):
            gr.usage("10/10/2026")


class TestPrompt(Base):
    def logged(self):
        p = self.tmp / "greenroom" / "prompts.jsonl"
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.is_file() else []

    def test_keyword_hits_one_hit_at_word_start_short_keywords_whole_word(self):
        fams = self.registry()["families"]
        hits = gr.keyword_hits("Add a GSAP scroll animation and fix the flaky Playwright test", fams)
        self.assertEqual(hits["gate-motion"], ["animat", "gsap", "scroll"])
        self.assertEqual(hits["gate-testing"], ["test", "playwright", "flaky"])
        self.assertEqual(gr.keyword_hits("build the information page", fams), {})  # no "ui", no "orm"
        self.assertIn("gate-design", gr.keyword_hits("the UI looks off", fams))

    def test_prompt_logs_gates_but_not_the_text_and_prints_nothing(self):
        code, out = self.cli(["prompt"], {"prompt": "Run the Prisma migration on the schema, secret-word-xyz", "session_id": "s9", "cwd": "C:/repo"})
        self.assertEqual((code, out), (0, ""))
        [rec] = self.logged()
        self.assertEqual(rec["session_id"], "s9")
        self.assertEqual(rec["cwd"], "C:/repo")
        self.assertEqual(rec["gates"], {"gate-data": ["prisma", "migration", "schema"]})
        self.assertRegex(rec["ts"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
        raw = (self.tmp / "greenroom" / "prompts.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("secret-word-xyz", raw)
        self.assertNotIn("Run the", raw)

    def test_prompt_never_fails(self):
        self.assertEqual(self.cli(["prompt"], "not json"), (0, ""))
        self.assertEqual(self.cli(["prompt"], {"prompt": 42}), (0, ""))
        (self.tmp / "greenroom" / "registry.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(self.cli(["prompt"], {"prompt": "gsap"}), (0, ""))
        self.assertEqual(self.logged(), [])

    def test_usage_crosses_prompts_with_the_transcripts(self):
        skill(self.tmp, "gsap-scroll", "Build GSAP scroll animations with ScrollTrigger and spring easing.")
        gr.sync()
        sk = str(self.tmp / "skills")
        p = self.tmp / "greenroom" / "prompts.jsonl"
        rec = lambda ts, sid, gates: {"ts": ts, "session_id": sid, "cwd": "x", "gates": gates}
        p.write_text("".join(json.dumps(r) + "\n" for r in [
            rec("2026-10-11T10:00:00.000Z", "a", {"gate-motion": ["gsap"]}),     # entered before the next prompt
            rec("2026-10-11T10:10:00.000Z", "a", {}),                            # no match
            rec("2026-10-11T10:20:00.000Z", "a", {"gate-motion": ["scroll"]}),   # candidate, gate entered earlier
            rec("2026-10-11T10:30:00.000Z", "b", {"gate-testing": ["test"]}),    # candidate: entry comes after next prompt
            rec("2026-10-11T10:40:00.000Z", "b", {"gate-data": ["sql"]}),        # read of the gate file: entered
            rec("2026-10-11T10:50:00.000Z", "zz", {"gate-data": ["sql"]}),       # no transcript
        ]), encoding="utf-8")
        proj = self.tmp / "projects" / "C--repo"
        jl(proj / "a.jsonl", MAP,
           tool("2026-10-11T10:01:00.000Z", "Skill", {"skill": "gate-motion"}),
           tool("2026-10-11T10:02:00.000Z", "Read", {"file_path": sk + "/gsap-scroll/SKILL.md"}),
           tool("2026-10-11T10:21:00.000Z", "Bash", {"command": "npm run build"}))
        jl(proj / "b.jsonl", user("2026-10-11T10:30:00.500Z", "hi"),
           tool("2026-10-11T10:41:00.000Z", "Read", {"file_path": sk + "/gate-data/SKILL.md"}),
           tool("2026-10-11T10:42:00.000Z", "Skill", {"skill": "gate-testing"}))
        pr = gr.usage("2026-10-10")["prompts"]
        self.assertEqual((pr["logged"], pr["matched"], pr["entered"], pr["no_transcript"]), (6, 5, 2, 1))
        self.assertEqual(pr["gates"]["gate-motion"], {"matched": 2, "entered": 1, "candidates": 1, "keywords": {"scroll": 1}})
        self.assertEqual(pr["gates"]["gate-testing"]["candidates"], 1)
        # per-gate counts only include prompts that can be checked against a transcript
        self.assertEqual(pr["gates"]["gate-data"], {"matched": 1, "entered": 1, "candidates": 0, "keywords": {}})
        self.assertEqual([(c["session_id"], c["gate"], c["gate_entered_earlier"]) for c in pr["candidates"]],
                         [("b", "gate-testing", False), ("a", "gate-motion", True)])
        out = self.cli(["usage", "--since", "2026-10-10"])[1]
        self.assertIn("CANDIDATES, not confirmed failures", out)
        self.assertIn("a  2026-10-11T10:20:00  gate-motion  scroll  (gate entered earlier)", out)


class TestUninstall(Base):
    def test_uninstall_restores_every_override_and_removes_generated_gates(self):
        skill(self.tmp, "gsap-scroll", "Build GSAP scroll animations with ScrollTrigger and spring easing.")
        skill(self.tmp, "prisma-cli", "Prisma ORM CLI: migrate, generate, database schema and query reference.")
        (self.tmp / "settings.json").write_text(json.dumps({"skillOverrides": {"prisma-cli": "off", "untouched": "on"}}), encoding="utf-8")
        settings = gr.read_json(self.tmp / "settings.json", {})
        install.add_hooks(settings)
        gr.write_json(self.tmp / "settings.json", settings)
        gr.sync()
        with redirect_stdout(io.StringIO()):
            install.uninstall()
        after = gr.read_json(self.tmp / "settings.json", {})
        self.assertEqual(after["skillOverrides"], {"prisma-cli": "off", "untouched": "on"})
        self.assertFalse((self.tmp / "skills" / "gate-motion").exists())
        self.assertTrue((self.tmp / "skills" / "gsap-scroll").exists())
        hooks = json.dumps(after.get("hooks", {}))
        self.assertNotIn("greenroom.py", hooks)

    def test_install_adds_the_three_hooks_once_and_uninstall_keeps_foreign_ones(self):
        foreign = {"hooks": [{"type": "command", "command": "other-tool"}]}
        settings = {"hooks": {"UserPromptSubmit": [foreign]}}
        install.add_hooks(settings)
        install.add_hooks(settings)  # idempotent
        for event, sub in (("SessionStart", "session"), ("PostToolUse", "posttool"), ("UserPromptSubmit", "prompt")):
            cmds = [h["command"] for g in settings["hooks"][event] for h in g["hooks"] if "greenroom.py" in h["command"]]
            self.assertEqual(len(cmds), 1, event)
            self.assertTrue(cmds[0].endswith(f" {sub}"), cmds[0])
        install.remove_hooks(settings)
        self.assertNotIn("greenroom.py", json.dumps(settings))
        self.assertEqual(settings["hooks"]["UserPromptSubmit"], [foreign])

    def test_hooks_use_the_python_alias_that_survives_upgrades(self):
        # 2026-11: sys.executable pointed into pythoncore-3.14-64; after 3.15 replaced it every hook failed silently.
        alias = self.tmp / "Python" / "bin" / "python.exe"
        alias.parent.mkdir(parents=True)
        alias.write_text("", encoding="utf-8")
        env = {"LOCALAPPDATA": str(self.tmp)}
        self.assertEqual(install.python_exe(env, windows=True), str(alias))
        self.assertEqual(install.python_exe(env, windows=False), sys.executable)
        self.assertEqual(install.python_exe({"LOCALAPPDATA": str(self.tmp / "none")}, windows=True), sys.executable)
        self.assertEqual(install.python_exe({}, windows=True), sys.executable)

    def test_reinstall_rewrites_a_hook_that_points_to_a_python_that_no_longer_exists(self):
        script = install.gr.paths()["data"] / "greenroom.py"
        stale = f'"C:\\Users\\x\\AppData\\Local\\Python\\pythoncore-3.14-64\\python.exe" -X utf8 "{script}" posttool'
        settings = {"hooks": {"PostToolUse": [{"matcher": "Bash|PowerShell", "hooks": [{"type": "command", "command": stale, "timeout": 30}]}]}}
        install.add_hooks(settings)
        cmds = [h["command"] for g in settings["hooks"]["PostToolUse"] for h in g["hooks"] if "greenroom.py" in h["command"]]
        self.assertEqual(cmds, [install.hook_cmd("posttool")])
        self.assertNotIn("pythoncore-3.14", json.dumps(settings))

    def test_reinstall_leaves_alone_a_hook_that_only_mentions_greenroom(self):
        script = install.gr.paths()["data"] / "greenroom.py"
        mine = [
            f'"C:\\old\\python.exe" -X utf8 "{script}" posttool 2>nul',
            f'pwsh -File wrap.ps1 "{script}" posttool',
            '"C:\\old\\python.exe" -X utf8 "D:\\elsewhere\\greenroom.py" posttool',
        ]
        settings = {"hooks": {"PostToolUse": [{"hooks": [{"type": "command", "command": c} for c in mine]}]}}
        install.add_hooks(settings)
        self.assertEqual([h["command"] for h in settings["hooks"]["PostToolUse"][0]["hooks"]], mine)


class TestInstallBackup(Base):
    def run_install(self):
        import argparse
        args = argparse.Namespace(registry=None, dry_run=False, yes=True)
        with redirect_stdout(io.StringIO()) as out:
            install.install(args)
        return out.getvalue()

    def backups(self):
        return sorted(self.tmp.glob("settings.json.bak-*"))

    def test_first_install_backs_up_settings_and_a_no_op_reinstall_does_not(self):
        skill(self.tmp, "gsap-scroll", "Build GSAP scroll animations with ScrollTrigger and spring easing.")
        self.run_install()
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual(json.loads(self.backups()[0].read_text(encoding="utf-8")), {"skillOverrides": {}})  # pre-write content
        time.sleep(1.1)  # the backup name has second resolution
        out = self.run_install()
        self.assertEqual(len(self.backups()), 1)
        self.assertIn("settings unchanged, no backup", out)

    def test_reinstall_that_changes_settings_backs_up_again(self):
        self.run_install()
        time.sleep(1.1)
        skill(self.tmp, "gsap-scroll", "Build GSAP scroll animations with ScrollTrigger and spring easing.")
        self.run_install()
        self.assertEqual(len(self.backups()), 2)


UI_GUARD = {
    "extensions": [".css", ".scss", ".html", ".htm", ".astro", ".tsx", ".jsx", ".vue", ".svelte"],
}
MOTION_GUARD = {
    "content": {"extensions": [".ts", ".js", ".css", ".tsx"], "patterns": ["gsap", "@keyframes"]},
}


class TestGuardCheck(Base):
    def problems(self, guard):
        reg = self.registry()
        reg["families"][0]["guard"] = guard
        (self.tmp / "greenroom" / "registry.json").write_text(json.dumps(reg), encoding="utf-8")
        return [p for p in gr.check()[0] if "guard" in p]

    def test_example_guards_are_clean(self):
        self.assertEqual([p for p in gr.check()[0] if "guard" in p], [])

    def test_valid_guard(self):
        self.assertEqual(self.problems({**UI_GUARD, **MOTION_GUARD}), [])

    def test_bad_guards(self):
        bad = ["nope", {"extensions": "css"}, {"extensions": ["css"]}, {"extensions": [1]},
               {"content": {"extensions": [".ts"], "patterns": ["(unclosed"]}},
               {"content": {"extensions": [".ts"]}}, {"content": {"patterns": ["x"]}},
               {"content": {"extensions": ".ts", "patterns": ["x"]}}, {"content": "x"}]
        for g in bad:
            self.assertTrue(self.problems(g), g)


class TestGuardMatch(unittest.TestCase):
    REG = {"families": [{"id": "design", "gate": "gate-design", "title": "UI", "skills": [], "guard": UI_GUARD},
                        {"id": "motion", "gate": "gate-motion", "title": "Motion", "skills": [], "guard": MOTION_GUARD},
                        {"id": "x", "gate": "gate-x", "title": "X", "skills": []}], "pending": []}

    def ids(self, path, text=""):
        return [f["id"] for f in gr.guard_families(self.REG, path, text)]

    def test_extension(self):
        self.assertEqual(self.ids("a/B.CSS"), ["design"])
        self.assertEqual(self.ids("a/x.py"), [])

    def test_content(self):
        self.assertEqual(self.ids("a.ts", "import gsap from 'gsap'"), ["motion"])
        self.assertEqual(self.ids("a.ts", "const a = 1"), [])
        self.assertEqual(self.ids("a.css", "@keyframes x {}"), ["design", "motion"])
        self.assertEqual(self.ids("a.py", "gsap"), [])

    def test_example_motion_patterns_skip_prose(self):
        reg = json.loads((ROOT / "registry.example.json").read_text(encoding="utf-8"))
        motion = next(f for f in reg["families"] if f["id"] == "motion")
        hit = lambda t: [f["id"] for f in gr.guard_families({"families": [motion], "pending": []}, "a.ts", t)]
        self.assertEqual(hit("import * as THREE from 'three'"), ["motion"])
        self.assertEqual(hit("// the three cards"), [])

    def test_new_text_of_each_tool(self):
        self.assertEqual(gr.guard_new_text("Write", {"content": "A"}), "A")
        self.assertEqual(gr.guard_new_text("Edit", {"new_string": "B", "old_string": "gsap"}), "B")
        self.assertEqual(gr.guard_new_text("MultiEdit", {"edits": [{"new_string": "C"}, {"new_string": "D"}]}), "C\nD")
        self.assertEqual(gr.guard_new_text("Write", {"content": 5}), "")


class TestPretool(Base):
    def setUp(self):
        super().setUp()
        reg = self.registry()
        for f in reg["families"]:
            if f["id"] == "design":
                f["skills"] = ["ui-polish", "gate-design"]
            if f["id"] == "motion":
                f["skills"] = ["gsap-scroll", "gate-motion"]
        (self.tmp / "greenroom" / "registry.json").write_text(json.dumps(reg), encoding="utf-8")
        self.sk = str(self.tmp / "skills")
        self.tp = self.tmp / "t.jsonl"

    def transcript(self, *records):
        jl(self.tp, *records)

    def gate(self, n, name):
        return tool(f"2026-11-30T10:00:{n:02d}.000Z", "Skill", {"skill": name})

    def read(self, n, folder):
        return tool(f"2026-11-30T10:00:{n:02d}.000Z", "Read", {"file_path": f"{self.sk}/{folder}/SKILL.md"})

    def pre(self, tool_name, inp, session="s1", transcript=True):
        from contextlib import redirect_stderr
        payload = {"tool_name": tool_name, "tool_input": inp, "session_id": session, "cwd": str(self.tmp)}
        if transcript:
            payload["transcript_path"] = str(self.tp)
        err = io.StringIO()
        with redirect_stderr(err):
            code, out = self.cli(["pretool"], payload)
        return code, out, err.getvalue()

    def write_css(self, session="s1", name="a.css", content="a{}"):
        return self.pre("Write", {"file_path": str(self.tmp / name), "content": content}, session)

    def test_closed_blocks_once(self):
        self.transcript(user("2026-11-30T09:00:00.000Z", "hi"))
        code, out, err = self.write_css()
        self.assertEqual((code, out), (2, ""))
        self.assertIn("a.css", err)
        self.assertIn("`gate-design` gate was not opened", err)
        self.assertIn("UI and web design", err)
        self.assertIn("The edit was NOT made.", err)
        self.assertNotIn("retry passes", err)
        self.assertEqual(self.write_css(), (0, "", ""))
        self.assertEqual(self.write_css(name="b.css"), (0, "", ""))  # once per session and gate, not per file

    def test_other_session_blocks_again(self):
        self.transcript(user("2026-11-30T09:00:00.000Z", "hi"))
        self.assertEqual(self.write_css("s1")[0], 2)
        self.assertEqual(self.write_css("s2")[0], 2)

    def test_opened_without_read_is_unread(self):
        self.transcript(self.gate(1, "gate-design"))
        code, _, err = self.write_css()
        self.assertEqual(code, 2)
        self.assertIn("is open but none of its sub-skills was read", err)
        self.assertEqual(self.write_css()[0], 0)

    def test_closed_then_unread_are_separate_keys(self):
        self.transcript(user("2026-11-30T09:00:00.000Z", "hi"))
        self.assertIn("not opened", self.write_css()[2])
        self.transcript(self.gate(1, "gate-design"))
        self.assertIn("none of its sub-skills", self.write_css()[2])
        self.assertEqual(self.write_css()[0], 0)

    def test_opened_and_read_passes(self):
        self.transcript(self.gate(1, "gate-design"), self.read(2, "ui-polish"))
        self.assertEqual(self.write_css(), (0, "", ""))
        keys = gr.read_json(gr.paths()["state"], {}).get("guard_blocks", {})
        self.assertEqual(keys, {})  # a pass records nothing

    def test_slash_command_opens_the_gate(self):
        self.transcript(user("2026-11-30T09:00:00.000Z", "<command-name>/gate-design</command-name>"),
                        self.read(2, "ui-polish"))
        self.assertEqual(self.write_css(), (0, "", ""))

    def test_shell_read_counts(self):
        for tool_name, cmd in (("Bash", f"cat {self.sk}/ui-polish/SKILL.md"),
                               ("PowerShell", f"Get-Content {self.sk}/ui-polish/SKILL.md")):
            self.transcript(self.gate(1, "gate-design"), tool("2026-11-30T10:00:02.000Z", tool_name, {"command": cmd}))
            self.assertEqual(self.write_css(), (0, "", ""), cmd)

    def test_read_of_another_family_does_not_count(self):
        self.transcript(self.gate(1, "gate-design"), self.read(2, "gsap-scroll"))
        self.assertEqual(self.write_css()[0], 2)

    def test_read_before_the_last_gate_invocation_does_not_count(self):
        self.transcript(self.gate(1, "gate-design"), self.read(2, "ui-polish"), self.gate(3, "gate-design"))
        self.assertEqual(self.write_css()[0], 2)

    def test_delegated_read_counts(self):
        self.transcript(self.gate(1, "gate-design"),
                        tool("2026-11-30T10:00:02.000Z", "Agent", {"prompt": f"read {self.sk}/ui-polish/SKILL.md"}))
        self.assertEqual(self.write_css(), (0, "", ""))

    def test_two_families_each_get_their_own_block(self):
        self.transcript(user("2026-11-30T09:00:00.000Z", "hi"))
        css = "@keyframes spin {}"
        first = self.write_css(content=css)
        second = self.write_css(content=css)
        self.assertEqual((first[0], second[0]), (2, 2))
        for gate in ("gate-design", "gate-motion"):  # registry order decides which one comes first
            self.assertEqual(sum(f"`{gate}` gate was not opened" in e for e in (first[2], second[2])), 1, gate)
        self.assertEqual(self.write_css(content=css)[0], 0)

    def test_content_match_on_ts(self):
        self.transcript(user("2026-11-30T09:00:00.000Z", "hi"))
        plain = self.pre("Edit", {"file_path": str(self.tmp / "a.ts"), "old_string": "gsap", "new_string": "const a = 1"})
        self.assertEqual(plain, (0, "", ""))
        code, _, err = self.pre("Edit", {"file_path": str(self.tmp / "a.ts"), "old_string": "x", "new_string": "gsap.to(a)"})
        self.assertEqual(code, 2)
        self.assertIn("gate-motion", err)

    def test_multiedit(self):
        self.transcript(user("2026-11-30T09:00:00.000Z", "hi"))
        code, _, _ = self.pre("MultiEdit", {"file_path": str(self.tmp / "a.js"),
                                            "edits": [{"old_string": "a", "new_string": "b"}, {"old_string": "c", "new_string": "gsap.to()"}]})
        self.assertEqual(code, 2)

    def test_unguarded_file_never_scans_the_transcript(self):
        from unittest import mock
        with mock.patch.object(gr, "scan_transcript", side_effect=AssertionError("scanned")):
            self.assertEqual(self.pre("Write", {"file_path": str(self.tmp / "a.py"), "content": "x"}), (0, "", ""))
            self.assertEqual(self.pre("Write", {"file_path": str(self.tmp / "a.ts"), "content": "x"}), (0, "", ""))
            self.assertEqual(self.pre("Read", {"file_path": str(self.tmp / "a.css")}), (0, "", ""))

    def test_never_fails_closed(self):
        self.assertEqual(self.cli(["pretool"], "not json"), (0, ""))
        self.assertEqual(self.cli(["pretool"], {"tool_name": "Write", "tool_input": "x"}), (0, ""))
        self.assertEqual(self.cli(["pretool"], {"tool_name": "Write", "tool_input": {"file_path": 5}}), (0, ""))
        self.assertEqual(self.pre("Write", {"file_path": "a.css", "content": ""}, transcript=False), (0, "", ""))
        self.tp = self.tmp / "missing.jsonl"
        self.assertEqual(self.write_css(), (0, "", ""))

    def test_no_registry(self):
        (self.tmp / "greenroom" / "registry.json").unlink()
        self.assertEqual(self.write_css(), (0, "", ""))

    def test_no_session_id_does_not_block(self):
        self.transcript(user("2026-11-30T09:00:00.000Z", "hi"))
        self.assertEqual(self.pre("Write", {"file_path": "a.css", "content": ""}, session=None), (0, "", ""))

    def test_shell_write_warns_once(self):
        self.transcript(user("2026-11-30T09:00:00.000Z", "hi"))
        code, out, err = self.pre("Bash", {"command": "echo x > a.css"})
        self.assertEqual((code, err), (0, ""))
        ctx = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(ctx["hookEventName"], "PreToolUse")
        self.assertIn("gate-design", ctx["additionalContext"])
        self.assertIn("skips the gate check", ctx["additionalContext"])
        self.assertEqual(self.pre("Bash", {"command": "echo y >> b.css"}), (0, "", ""))

    def test_shell_pure_reads_do_not_warn(self):
        self.transcript(user("2026-11-30T09:00:00.000Z", "hi"))
        for cmd in ("cat a.css", "grep foo a.tsx", "ls src", "grep x a.css 2>/dev/null",
                    "cat a.css 2>&1 | head", "Get-Content a.css 2>$null"):
            self.assertEqual(self.pre("Bash", {"command": cmd}), (0, "", ""), cmd)

    def test_shell_write_indicators(self):
        self.transcript(user("2026-11-30T09:00:00.000Z", "hi"))
        for i, cmd in enumerate(("sed -i s/a/b/ a.css", "Set-Content a.css x", "cp b.css a.css", "tee a.html",
                                 "python -c \"open('a.css','w')\"")):
            code, out, _ = self.pre("PowerShell", {"command": cmd}, session=f"s{i}")
            self.assertEqual(code, 0, cmd)
            self.assertIn("gate-design", out, cmd)

    def test_shell_ok_when_gate_opened_and_read(self):
        self.transcript(self.gate(1, "gate-design"), self.read(2, "ui-polish"))
        self.assertEqual(self.pre("Bash", {"command": "echo x > a.css"}), (0, "", ""))

    def test_state_only_touches_guard_blocks_and_prunes(self):
        from datetime import datetime, timedelta, timezone
        old = (datetime.now(timezone.utc) - timedelta(hours=60)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        gr.write_json(gr.paths()["state"], {"managed_overrides": {"x": None}, "connectors_on": {"Vercel": {}},
                                            "guard_blocks": {"old": {"gate-design:closed": old}}})
        self.transcript(user("2026-11-30T09:00:00.000Z", "hi"))
        self.assertEqual(self.write_css()[0], 2)
        st = gr.read_json(gr.paths()["state"], {})
        self.assertEqual(st["managed_overrides"], {"x": None})
        self.assertIn("Vercel", st["connectors_on"])
        self.assertEqual(list(st["guard_blocks"]), ["s1"])
        self.assertIn("gate-design:closed", st["guard_blocks"]["s1"])


class TestLegacyGuard(Base):
    def test_no_warning_when_clean(self):
        self.assertEqual(install.legacy_guard_warnings({}, self.tmp), [])

    def test_script_on_disk(self):
        (self.tmp / "hooks").mkdir()
        (self.tmp / "hooks" / "skill-gate-read-guard.ps1").write_text("x", encoding="utf-8")
        w = install.legacy_guard_warnings({}, self.tmp)
        self.assertEqual(len(w), 1)
        self.assertIn("skill-gate-read-guard", w[0])

    def test_mentioned_in_settings(self):
        s = {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "pwsh write-guards.ps1 skill-gate-read-guard"}]}]}}
        self.assertEqual(len(install.legacy_guard_warnings(s, self.tmp)), 1)

    def test_both_gives_one_warning(self):
        (self.tmp / "hooks").mkdir()
        (self.tmp / "hooks" / "skill-gate-read-guard.ps1").write_text("x", encoding="utf-8")
        s = {"hooks": {"PreToolUse": [{"hooks": [{"command": "skill-gate-read-guard"}]}]}}
        self.assertEqual(len(install.legacy_guard_warnings(s, self.tmp)), 1)

    def test_install_prints_it_and_never_touches_the_script(self):
        (self.tmp / "hooks").mkdir()
        f = self.tmp / "hooks" / "skill-gate-read-guard.ps1"
        f.write_text("x", encoding="utf-8")
        import argparse
        with redirect_stdout(io.StringIO()) as out:
            install.install(argparse.Namespace(registry=None, dry_run=False, yes=True))
        self.assertIn("skill-gate-read-guard", out.getvalue())
        self.assertEqual(f.read_text(encoding="utf-8"), "x")


class TestPretoolInstall(Base):
    def groups(self, settings):
        return [g for g in settings["hooks"]["PreToolUse"] if any("greenroom.py" in h["command"] for h in g["hooks"])]

    def test_adds_once_and_removes(self):
        foreign = {"matcher": "Edit", "hooks": [{"type": "command", "command": "other"}]}
        settings = {"hooks": {"PreToolUse": [foreign]}}
        install.add_hooks(settings)
        install.add_hooks(settings)
        g = self.groups(settings)
        self.assertEqual(len(g), 1)
        self.assertEqual(g[0]["matcher"], "Edit|Write|MultiEdit|Bash|PowerShell")
        self.assertEqual(g[0]["hooks"], [{"type": "command", "command": install.hook_cmd("pretool"), "timeout": 30}])
        install.remove_hooks(settings)
        self.assertNotIn("greenroom.py", json.dumps(settings))
        self.assertEqual(settings["hooks"]["PreToolUse"], [foreign])

    def test_reinstall_refreshes_a_stale_python(self):
        script = install.gr.paths()["data"] / "greenroom.py"
        stale = f'"C:/gone/python.exe" -X utf8 "{script}" pretool'
        settings = {"hooks": {"PreToolUse": [{"matcher": "Write", "hooks": [{"type": "command", "command": stale}]}]}}
        install.add_hooks(settings)
        self.assertEqual(settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"], install.hook_cmd("pretool"))
        self.assertEqual(len(settings["hooks"]["PreToolUse"]), 1)


if __name__ == "__main__":
    unittest.main()
