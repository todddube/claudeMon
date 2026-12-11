"""The Token burn animation: the dot gauge, the frame clock, and the Settings switch."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402


def lines(out):
    return out.splitlines()


class DotGauge(unittest.TestCase):
    def test_fill_half_and_empty_cells(self):
        out = support.ui(
            "app = make_app(10, 80)\n"
            "for frac in (0, 0.25, 0.5, 0.55, 1, 1.5, None):\n"
            "    app.win.erase(); app.scr.dots(0, 0, 10, frac)\n"
            "    print(repr(text(app).splitlines()[0][:10]))\n", self.home)
        self.assertEqual(lines(out), [repr("··········"), repr("●●•·······"), repr("●●●●●·····"),
                                      repr("●●●●●•····"), repr("●●●●●●●●●●"), repr("●●●●●●●●●●"),
                                      repr("··········")], out)

    @classmethod
    def setUpClass(cls):
        cls.demo = support.DemoHome()
        cls.home = cls.demo.start()

    @classmethod
    def tearDownClass(cls):
        cls.demo.stop()


class BurnAnimation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.demo = support.DemoHome()
        cls.home = cls.demo.start()

    @classmethod
    def tearDownClass(cls):
        cls.demo.stop()

    def test_the_spinner_and_comets_follow_the_frame(self):
        # Compare the animated glyphs only: the header clock and the charts move with real time.
        out = support.ui(
            "app = make_app(40, 140)\n"
            "def comets():\n"
            "    return [r.index('◆') for r in text(app).splitlines() if '╰' in r and '◆' in r]\n"
            "a, ca = text(app), comets()\n"
            "app.frame = 3; app.draw(); b, cb = text(app), comets()\n"
            "print('⠋ Working' in a, '⠸' in a, '⠸ Working' in b, bool(ca), ca != cb)\n", self.home)
        self.assertEqual(lines(out), ["True False True True True"], out)

    def test_off_draws_the_plain_badge_and_no_comet_or_spinner(self):
        out = support.ui(
            "app = make_app(40, 140, animate=False)\n"
            "for f in (0, 5):\n"
            "    app.frame = f; app.draw(); t = text(app)\n"
            "    print('● Working' in t, any(c in t for c in '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'),\n"
            "          any('◆' in r for r in t.splitlines() if '╰' in r))\n", self.home)
        self.assertEqual(lines(out), ["True False False", "True False False"], out)

    def test_only_the_burn_page_with_nothing_over_it_animates(self):
        out = support.ui(
            "app = make_app(40, 140)\n"
            "print(app.animating())\n"
            "key(app, '2'); print(app.animating())\n"
            "key(app, '1', '?'); print(app.animating())\n"
            "key(app, '\\x1b', 'z'); print(app.animating())\n", self.home)
        self.assertEqual(lines(out), ["True", "False", "False", "False"], out)

    def test_A_on_settings_switches_it_and_it_is_saved(self):
        out = support.ui(
            "app = make_app(40, 140)\n"
            "key(app, 's', 'A'); print(app.animate, app.flash)\n"
            "app.save()\n"
            "from claudemon.core import config\n"
            "print(config.load().get('animate'))\n"
            "print(make_app(40, 140, **config.load()).animate)\n"
            "key(app, 'A'); print(app.animate)\n", self.home)
        self.assertEqual(lines(out), ["False animation off", "False", "False", "True"], out)
