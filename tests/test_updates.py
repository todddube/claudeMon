"""The new-version notice: version comparison, the upgrade command per install route, the daily
GitHub check (with a fake opener: these tests never touch the network), and how the App shows it."""

import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402

sys.path.insert(0, str(support.ROOT / "src"))
from claudemon.core import updates  # noqa: E402


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def opener_for(payload):
    def opener(req, timeout):
        assert req.full_url == updates.API_URL and timeout == updates.TIMEOUT
        assert req.get_header("User-agent").startswith("claudeMon/")
        return FakeResponse(json.dumps(payload).encode())
    return opener


def failing_opener(req, timeout):
    raise OSError("offline")


class Versions(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(updates.parse("v0.2.10"), (0, 2, 10))
        self.assertEqual(updates.parse("1.0"), (1, 0))
        for bad in (None, "", "main", "v1.2.3-rc1", "1..2"):
            self.assertIsNone(updates.parse(bad), bad)

    def test_newer_compares_numerically(self):
        self.assertTrue(updates.newer("0.2.10", "0.2.9"))
        self.assertTrue(updates.newer("v1.0.0", "0.9.9"))
        self.assertFalse(updates.newer("0.2.0", "0.2.0"))
        self.assertFalse(updates.newer("0.1.9", "0.2.0"))
        self.assertFalse(updates.newer("garbage", "0.2.0"))


class UpgradeCommand(unittest.TestCase):
    def test_routes(self):
        cases = {
            "/opt/homebrew/Cellar/claudemon/0.2.0/libexec/lib/python3.14/site-packages/claudemon":
                "brew upgrade claudemon",
            "/opt/homebrew/Cellar/claudemon/HEAD-d8b1666/libexec/lib/python3.14/site-packages/claudemon":
                "brew upgrade --fetch-HEAD claudemon",
            "/Users/x/.local/share/uv/tools/claudemon/lib/python3.13/site-packages/claudemon":
                "uv tool upgrade claudeMon",
            str(updates.CLAUDE_HOME / "plugins" / "cache" / "claudemon" / "src" / "claudemon"):
                "claude plugin update claudemon@claudemon",
            "/nowhere/site-packages/claudemon": updates.RELEASES_URL,
        }
        for path, want in cases.items():
            self.assertEqual(updates.upgrade_command(path), want, path)

    def test_a_clone_pulls(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / ".git").mkdir()
            self.assertEqual(updates.upgrade_command(Path(d) / "src" / "claudemon"), "git pull")


class Check(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        state = Path(self._tmp.name) / "claudemon"
        self.patches = [mock.patch.object(updates, "STATE_DIR", state),
                        mock.patch.object(updates, "CACHE_FILE", state / "update.json"),
                        mock.patch.dict(os.environ, {"CLAUDEMON_NO_UPDATE_CHECK": "0", "CLAUDEMON_DEMO": ""})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self._tmp.cleanup()

    def test_due(self):
        now = 1_000_000.0
        self.assertTrue(updates.due({}, now))
        self.assertFalse(updates.due({"checked": now - 3600, "ok": True}, now))
        self.assertTrue(updates.due({"checked": now - 25 * 3600, "ok": True}, now))
        self.assertFalse(updates.due({"checked": now - 600, "ok": False}, now))
        self.assertTrue(updates.due({"checked": now - 3700, "ok": False}, now))
        self.assertTrue(updates.due({"checked": now + 3600, "ok": True}, now), "a clock that went back")

    def test_success_is_cached_for_a_day(self):
        url = "https://github.com/todddube/claudeMon/releases/tag/v9.9.9"
        cache = updates.check(opener=opener_for({"tag_name": "v9.9.9", "html_url": url}))
        self.assertEqual((cache["latest"], cache["url"], cache["ok"]), ("9.9.9", url, True))
        self.assertEqual(updates.read_cache(), cache)
        self.assertEqual(updates.check(opener=failing_opener), cache, "not due: no second request")

    def test_failure_keeps_the_last_answer_and_retries_sooner(self):
        updates.check(opener=opener_for({"tag_name": "v9.9.9"}))
        cache = updates.check(force=True, opener=failing_opener)
        self.assertEqual((cache["latest"], cache["ok"]), ("9.9.9", False))
        self.assertEqual(cache["url"], updates.RELEASES_URL)

    def test_the_failure_reason_is_kept_for_settings(self):
        with mock.patch.object(updates, "has_ssl", lambda: True):     # whatever this machine's Python has
            cache = updates.check(opener=failing_opener)
        self.assertEqual(cache["error"], "offline")
        self.assertIn("GitHub not reached (offline)", updates.status_line({})[0])
        with mock.patch.object(updates, "has_ssl", lambda: False):
            cache = updates.check(force=True, opener=failing_opener)
            self.assertEqual(cache["error"], "this Python has no SSL")
            self.assertEqual(updates.status_line({})[1], "warn")
        ok = updates.check(force=True, opener=opener_for({"tag_name": "v0.0.1"}))
        self.assertNotIn("error", ok)

    def test_a_release_without_a_version_is_a_failure(self):
        cache = updates.check(opener=opener_for({"tag_name": "nightly"}))
        self.assertFalse(cache["ok"])
        self.assertNotIn("latest", cache)

    def test_notice(self):
        cache = {"latest": "0.3.0", "ok": True, "url": "https://x"}
        n = updates.notice({}, running="0.2.0", on_disk="0.2.0", cache=cache)
        self.assertEqual((n.kind, n.version, n.url), ("release", "0.3.0", "https://x"))
        self.assertIn("0.3.0", n.long())
        self.assertIsNone(updates.notice({}, running="0.3.0", on_disk="0.3.0", cache=cache))
        self.assertIsNone(updates.notice({"update_check": False}, running="0.2.0", on_disk="0.2.0", cache=cache))
        # Installed but not running: restart, which may be all the upgrade there is. Works with the check off.
        for cfg in ({}, {"update_check": False}):
            n = updates.notice(cfg, running="0.2.0", on_disk="0.3.0", cache=cache)
            self.assertEqual((n.kind, n.version), ("restart", "0.3.0"))
        n = updates.notice({}, running="0.2.0", on_disk="0.2.5", cache=cache)
        self.assertEqual(n.kind, "restart")

    def test_env_turns_it_off(self):
        with mock.patch.dict(os.environ, {"CLAUDEMON_NO_UPDATE_CHECK": "1"}):
            self.assertFalse(updates.enabled({}))
        with mock.patch.dict(os.environ, {"CLAUDEMON_DEMO": "1"}):
            self.assertFalse(updates.enabled({}))
        self.assertTrue(updates.enabled({}))
        self.assertFalse(updates.enabled({"update_check": False}))

    def test_installed_version_reads_the_package_on_disk(self):
        from claudemon import __version__
        self.assertEqual(updates.installed_version(), __version__)

    def test_installed_version_follows_brew_opt_after_an_upgrade(self):
        # The running 0.2.0 Cellar folder is gone (brew upgrade removed it); opt/claudemon is 0.3.0.
        root = Path(self._tmp.name) / "homebrew"
        site = "libexec/lib/python3.14/site-packages/claudemon"
        new = root / "Cellar" / "claudemon" / "0.3.0" / site
        new.mkdir(parents=True)
        (new / "__init__.py").write_text('__version__ = "0.3.0"\n')
        (root / "opt").mkdir()
        (root / "opt" / "claudemon").symlink_to(root / "Cellar" / "claudemon" / "0.3.0")
        old = root / "Cellar" / "claudemon" / "0.2.0" / site
        self.assertEqual(updates.installed_version(old), "0.3.0")
        self.assertIsNone(updates.installed_version(Path(self._tmp.name) / "gone" / "claudemon"))


class InTheApp(unittest.TestCase):
    """A cached newer release shows in the header, the footer, a flash and Settings; V turns it off."""

    @classmethod
    def setUpClass(cls):
        cls.home = support.DemoHome()
        cls.home.start()
        state = Path(cls.home.path) / "claudemon"
        state.mkdir(exist_ok=True)
        (state / "update.json").write_text(json.dumps(
            {"checked": time.time(), "ok": True, "latest": "9.9.9", "url": updates.RELEASES_URL}))

    @classmethod
    def tearDownClass(cls):
        cls.home.stop()

    def run_ui(self, code):
        # demo=False: CLAUDEMON_DEMO would turn the check off. CLAUDEMON_NO_UPDATE_CHECK=0 turns it on.
        return support.ui(code, self.home.path, demo=False, env={"CLAUDEMON_NO_UPDATE_CHECK": "0"})

    def test_chip_footer_flash_and_settings(self):
        out = self.run_ui(
            "from claudemon.core import updates\n"
            "app = make_app(40, 160)\n"
            "print('FLASH', app.flash)\n"
            "key(app, 'x')\n"                       # any key clears the flash
            "t = text(app)\n"
            "print('HEADER', t.splitlines()[0])\n"
            "print('FOOTER', t.splitlines()[-1])\n"
            "key(app, 's')\n"
            "print('SETTINGS', text(app))\n"
            "key(app, 'V')\n"
            "print('OFF', app.update, app.cfg.get('update_check'), app.flash)\n"
            "print('THREAD', updates._thread)\n")
        lines = {ln.split(" ", 1)[0]: ln for ln in out.splitlines() if ln.split(" ", 1)[0].isupper()}
        self.assertIn("claudeMon 9.9.9 is out: ", lines["FLASH"])
        self.assertIn("⬆ v9.9.9 available (s)", lines["HEADER"])
        self.assertIn("⬆ v9.9.9 available (s)", lines["FOOTER"])
        settings = out[out.index("SETTINGS"):out.index("\nOFF")]
        self.assertIn("9.9.9 available", settings)
        self.assertIn("Upgrade", settings)
        self.assertIn("git pull", settings)                # this checkout is a clone
        self.assertEqual(lines["OFF"], "OFF None False new-version check: off")
        self.assertEqual(lines["THREAD"], "THREAD None", "an App outside run() never asks GitHub")

    def test_mini_footer(self):
        # The tap warning comes first (it costs data); with the tap on, the notice takes its place.
        out = self.run_ui("app = make_app(12, 74, mini=True)\nkey(app, 'x')\n"
                          "app.tap_ok = False\napp.draw()\nprint(text(app).splitlines()[-1])\n"
                          "app.tap_ok = True\napp.draw()\nprint(text(app).splitlines()[-1])\n")
        tap_off, tap_on = out.splitlines()[-2:]
        self.assertIn("tap off", tap_off)
        self.assertIn("⬆ v9.9.9 available", tap_on)
        self.assertNotIn("(s)", tap_on)


if __name__ == "__main__":
    unittest.main()
