"""New-version notices: is a newer claudeMon released, or already installed and waiting for a restart?

Two checks, both cheap:
- The release check asks GitHub for the latest release at most once a day (once an hour after a
  failure), in a background thread with a short timeout. Its answer is cached in
  ~/.claude/claudemon/update.json, so every open window shares one check. It is claudeMon's only
  network request; config "update_check": false, CLAUDEMON_NO_UPDATE_CHECK=1 or CLAUDEMON_DEMO turn
  it off.
- The installed check re-reads __version__ from the package on disk, so a window started before a
  `brew upgrade`, `git pull` or plugin update can say it is out of date. Local only, always on.

notice() combines them for the UI. Nothing here raises: a failed check is simply no notice."""

import json
import os
import re
import sys
import threading
import time
import urllib.request
from pathlib import Path

from claudemon import __version__
from claudemon.core.paths import CLAUDE_HOME, STATE_DIR

REPO = "todddube/claudeMon"
API_URL = "https://api.github.com/repos/%s/releases/latest" % REPO
RELEASES_URL = "https://github.com/%s/releases" % REPO
CACHE_FILE = STATE_DIR / "update.json"
CHECK_EVERY = 24 * 3600          # after a successful check
RETRY_EVERY = 3600               # after a failed one (offline, rate-limited)
TIMEOUT = 3.0

PKG_DIR = Path(__file__).resolve().parent.parent      # src/claudemon, or site-packages/claudemon
_VERSION_RE = re.compile(r'(?m)^__version__ = "([^"]+)"')

_lock = threading.Lock()
_thread = None


def parse(v):
    """'v0.2.10' -> (0, 2, 10); None when it is not a dotted version."""
    m = re.match(r"v?(\d+(?:\.\d+)*)$", (v or "").strip())
    return tuple(int(n) for n in m.group(1).split(".")) if m else None


def newer(a, b):
    """True when version a is newer than version b (both strings)."""
    pa, pb = parse(a), parse(b)
    return bool(pa and pb and pa > pb)


def env_off():
    """True when the environment turns the release check off, whatever config says."""
    return os.environ.get("CLAUDEMON_NO_UPDATE_CHECK") == "1" or bool(os.environ.get("CLAUDEMON_DEMO"))


def enabled(cfg):
    return not env_off() and cfg.get("update_check", True) is not False


def installed_version(pkg_dir=None):
    """__version__ as the package on disk says now, which can be newer than the running one.

    A Homebrew install runs from a versioned Cellar folder that `brew upgrade` deletes, so for those
    the version is read through the stable opt/claudemon link to whatever is installed now."""
    pkg_dir = Path(pkg_dir or PKG_DIR)
    inits = [pkg_dir / "__init__.py"]
    p = str(pkg_dir)
    if "/Cellar/claudemon/" in p:
        opt = Path(p.split("/Cellar/claudemon/")[0]) / "opt" / "claudemon"
        inits = sorted(opt.glob("libexec/lib/python*/site-packages/claudemon/__init__.py")) + inits
    for init in inits:
        try:
            m = _VERSION_RE.search(init.read_text(encoding="utf-8"))
        except OSError:
            continue
        if m:
            return m.group(1)
    return None


def upgrade_command(pkg_dir=None):
    """How this copy of claudeMon is upgraded, judged by where it runs from."""
    p = str(pkg_dir or PKG_DIR)
    if "/Cellar/claudemon/" in p:
        head = "/Cellar/claudemon/HEAD" in p
        return "brew upgrade --fetch-HEAD claudemon" if head else "brew upgrade claudemon"
    if "/uv/tools/" in p:
        return "uv tool upgrade claudeMon"
    if str(CLAUDE_HOME / "plugins") in p:
        return "claude plugin update claudemon@claudemon"
    if (Path(p).parent.parent / ".git").exists():        # src/claudemon in a clone
        return "git pull"
    return RELEASES_URL


# ── the release check ────────────────────────────────────────────────────────
def read_cache():
    try:
        with open(CACHE_FILE, "rb") as fh:
            data = json.loads(fh.read())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_cache(data):
    tmp = CACHE_FILE.with_name(".update.%d.tmp" % os.getpid())
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, CACHE_FILE)
    except (OSError, TypeError, ValueError):
        try:
            tmp.unlink()
        except OSError:
            pass


def due(cache, now=None):
    now = time.time() if now is None else now
    checked = cache.get("checked")
    if not isinstance(checked, (int, float)) or checked > now:
        return True
    return now - checked >= (CHECK_EVERY if cache.get("ok") else RETRY_EVERY)


def fetch_latest(opener=None):
    """(version, url) of the latest GitHub release. Raises on any failure."""
    req = urllib.request.Request(API_URL, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "claudeMon/%s (+https://github.com/%s)" % (__version__, REPO),
    })
    with (opener or urllib.request.urlopen)(req, timeout=TIMEOUT) as resp:
        data = json.loads(resp.read(256 * 1024))
    tag = data.get("tag_name") if isinstance(data, dict) else None
    if not parse(tag):
        raise ValueError("no version in the latest release: %r" % (tag,))
    url = data.get("html_url")
    return tag.lstrip("v"), url if isinstance(url, str) and url.startswith("https://") else RELEASES_URL


def has_ssl():
    try:
        import ssl  # noqa: F401  (a Python built against a since-removed OpenSSL has none)
    except ImportError:
        return False
    return True


def reason(exc):
    """A few words on why the check failed, for the Settings page."""
    if not has_ssl():
        return "this Python has no SSL"
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return "GitHub said %d" % code
    why = getattr(exc, "reason", None) or exc
    text = str(why).strip() or type(exc).__name__
    return "timed out" if "timed out" in text else text[:40]


def check(force=False, opener=None):
    """Ask GitHub when the cache is due (or force), and cache the answer. Returns the cache."""
    with _lock:
        cache = read_cache()
        if not force and not due(cache):
            return cache
        try:
            latest, url = fetch_latest(opener)
            cache = {"checked": time.time(), "ok": True, "latest": latest, "url": url}
        except Exception as e:                   # offline, rate-limited, GitHub down: try again later
            cache = dict(cache, checked=time.time(), ok=False, error=reason(e))
        _write_cache(cache)
        return cache


def check_in_background(cfg, force=False):
    """Start check() on a daemon thread when enabled and due; never blocks the UI."""
    global _thread
    if not enabled(cfg) or (_thread and _thread.is_alive()):
        return
    if not force and not due(read_cache()):
        return
    _thread = threading.Thread(target=check, kwargs={"force": force}, name="claudemon-update", daemon=True)
    _thread.start()


# ── what the UI shows ────────────────────────────────────────────────────────
class Notice:
    """kind 'restart' (a newer version is installed; this window runs the old one) or 'release'
    (a newer version is out); version is the newer one, command how to get it."""

    def __init__(self, kind, version, command, url=None):
        self.kind, self.version, self.command, self.url = kind, version, command, url

    def short(self):
        return "↻ v%s installed: restart" % self.version if self.kind == "restart" else "⬆ v%s available (s)" % self.version

    def long(self):
        if self.kind == "restart":
            return "claudeMon %s is installed: quit and reopen to run it" % self.version
        return "claudeMon %s is out: %s" % (self.version, self.command)

    def __eq__(self, other):
        return isinstance(other, Notice) and (self.kind, self.version) == (other.kind, other.version)

    def __repr__(self):
        return "Notice(%r, %r)" % (self.kind, self.version)


def notice(cfg, running=__version__, on_disk=None, cache=None):
    """The notice to show now, or None. A restart beats a release: restarting may be all it takes."""
    on_disk = installed_version() if on_disk is None else on_disk
    if newer(on_disk, running):
        return Notice("restart", on_disk, "restart claudeMon")
    if not enabled(cfg):
        return None
    cache = read_cache() if cache is None else cache
    latest = cache.get("latest")
    if isinstance(latest, str) and newer(latest, running) and newer(latest, on_disk or running):
        return Notice("release", latest, upgrade_command(), cache.get("url") or RELEASES_URL)
    return None


def status_line(cfg, running=__version__):
    """The Settings page's Version value: (text, level) where level is 'ok', 'warn' or 'dim'."""
    n = notice(cfg, running)
    if n and n.kind == "restart":
        return "%s running · %s installed: restart" % (running, n.version), "warn"
    if n:
        return "%s · %s available" % (running, n.version), "warn"
    if not enabled(cfg):
        return "%s · new-version check off%s" % (running, "" if env_off() else " (V)"), "dim"
    cache = read_cache()
    if cache.get("ok"):
        return "%s · up to date · checked daily (V)" % running, "ok"
    if cache.get("checked"):
        why = cache.get("error")
        why = " (%s)" % why if isinstance(why, str) and why else ""
        level = "warn" if why == " (this Python has no SSL)" else "dim"
        return "%s · GitHub not reached%s, retrying hourly (V)" % (running, why), level
    return "%s · checking GitHub daily (V)" % running, "dim"


if __name__ == "__main__":                       # python3 -m claudemon.core.updates: check now, print the result
    print(json.dumps(check(force=True)), file=sys.stdout)
