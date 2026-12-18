"""LeGo1 RGB Restore: bring the first-generation Legion Go (83E1) joystick ring lighting back
after sleep on Bazzite.

Why the rings stay dark: the Steam client fades the rings to brightness 0 just before suspend,
and the controller stores that 0. On resume the controller re-enumerates over USB, the kernel
recreates the LED device (go:rgb:joystick_rings from hid-lenovo-go), and nothing writes the
brightness back.

What this plugin does: after each wake it waits for the recreated LED to become writable
(Bazzite's 70-steam-jupiter-leds.rules widens it about 2.4 s after resume) and writes, once,
the brightness Steam itself would write for your saved Customization setting. Steam stores the
slider (0-1) in userdata/<account>/config/localconfig.vdf under "LEDManager"; the driver value
is floor(100 * slider^2.2) (0.5 -> 21, 0.48 -> 19, measured). The driver's own cached
brightness is not used as the target because it can read 0 while the rings are lit.

Limits: writes only the brightness file, only when the ring reads 0 after a wake and lighting
is enabled. Never changes colour, effect, mode or permissions. Runs as the normal user (no
Decky "root" flag). Logs brightness values and timings only; the account path is never logged.
"""
import asyncio, glob, json, os, re, time
from collections import deque

try:
    import decky
except ImportError:  # local tests
    decky = None

LED = "/sys/class/leds/go:rgb:joystick_rings"
DMI = "/sys/class/dmi/id/product_name"
SAMPLE = 0.5      # awake sampling of the cached value (no HID traffic)
PRE_FADE = 5.0    # use the value from this long before the freeze, ahead of Steam's fade
WINDOW = 20.0     # how long after wake to wait for a writable node
POLL = 0.1        # condition polling while waiting for the node
HISTORY = 120     # samples kept (60 s)
GAP = 1.0         # growth of (boottime - monotonic) that means the system was suspended
GAMMA = 2.2       # Steam slider -> driver brightness curve


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def suspended_seconds():
    """CLOCK_BOOTTIME counts suspend and CLOCK_MONOTONIC does not, so their difference grows by
    the suspend length the moment processes are thawed. No counters, no sleeps."""
    return time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()


def steam_home():
    home = getattr(decky, "DECKY_USER_HOME", None) or os.path.expanduser("~")
    return os.path.join(home, ".local", "share", "Steam")


def parse_led_manager(text):
    """(enabled, slider) from a localconfig.vdf LEDManager block, or None."""
    i = text.find('"LEDManager"')
    if i < 0:
        return None
    block = text[i:i + 600]  # tolerant of nested sections and ordering
    e = re.search(r'"Enabled"\s*"(\d+)"', block)
    b = re.search(r'"Brightness"\s*"([0-9.]+)"', block)
    if not e or not b:
        return None
    return e.group(1) != "0", min(max(float(b.group(1)), 0.0), 1.0)


def steam_lookup():
    """Counts only, for the log: where the lookup looked and what it found."""
    files = glob.glob(os.path.join(steam_home(), "userdata", "*", "config", "localconfig.vdf"))
    return dict(home_is_user=steam_home().startswith("/home/"), steam_dir=os.path.isdir(steam_home()),
                files=len(files))


def steam_setting():
    """Saved Steam ring setting from the most recently written localconfig.vdf. The path holds an
    account id, so it is never logged."""
    files = glob.glob(os.path.join(steam_home(), "userdata", "*", "config", "localconfig.vdf"))
    for path in sorted(files, key=lambda f: os.path.getmtime(f), reverse=True):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                found = parse_led_manager(f.read())
        except OSError:
            continue
        if found:
            return found
    return None


def driver_value(slider, maximum=100):
    return int(maximum * slider ** GAMMA) if slider > 0 else 0


def brightness():
    v = read(LED + "/brightness")
    return int(v) if v is not None and v.isdecimal() else None


def node():
    try:
        return os.stat(LED + "/brightness").st_ino
    except OSError:
        return None


def desired_before(history, freeze):
    """Last sampled brightness at least PRE_FADE seconds before the freeze, or None."""
    value = None
    for t, b in history:
        if t <= freeze - PRE_FADE and b is not None:
            value = b
    return value


def write_brightness(value):
    fd = os.open(LED + "/brightness", os.O_WRONLY)
    try:
        data = ("%d\n" % value).encode("ascii")
        if os.write(fd, data) != len(data):
            raise OSError("incomplete write")
    finally:
        os.close(fd)


class Restorer:
    def __init__(self, log, status_path=None, clock=time.time, mono=time.monotonic, sleep=asyncio.sleep,
                 gap=suspended_seconds, setting=steam_setting):
        self.log, self.status_path = log, status_path
        self.gap, self.setting = gap, setting
        self.clock, self.mono, self.sleep = clock, mono, sleep
        self.history = deque(maxlen=HISTORY)
        self.last = None

    def record(self, **data):
        self.last = dict(time=self.clock(), **data)
        self.log(json.dumps(self.last))
        if self.status_path:
            try:
                tmp = self.status_path + ".tmp"
                with open(tmp, "w") as f:
                    json.dump(self.last, f)
                os.replace(tmp, self.status_path)
            except OSError:
                pass

    async def after_wake(self, freeze):
        saved = self.setting()
        if saved is not None:
            enabled, slider = saved
            want = driver_value(slider) if enabled else 0
            source = "steam"
            if not want:
                self.record(result="skipped", reason="Steam ring lighting is off", slider=slider)
                return
        else:
            want = desired_before(self.history, freeze)
            source = "pre-sleep sample"
            if not want:
                self.record(result="skipped", reason="lights were off before sleep" if want == 0 else "no pre-sleep sample")
                return
        start = self.mono()
        disabled = False
        written = []  # inodes written this wake; the old node may linger briefly before removal
        while self.mono() - start < WINDOW and len(written) < 2:
            # Condition wait: node present, writable by this user, and lighting still enabled.
            ino = node()
            if ino is not None and ino not in written and os.access(LED + "/brightness", os.W_OK):
                now = brightness()
                if now is None:
                    pass
                elif now != 0:
                    if not written:
                        self.record(result="skipped", reason="already lit", value=now, wanted=want)
                        return
                elif (state := read(LED + "/enabled")) != "true":
                    # The old node is still being torn down for ~2 s after thaw and its attributes
                    # cannot be read. Keep waiting; only an explicit "false" counts.
                    disabled = disabled or state == "false"
                else:
                    seconds = round(self.mono() - start, 2)
                    try:
                        write_brightness(want)
                    except OSError as exc:
                        self.record(result="failed", errno=exc.errno, wanted=want, seconds=seconds)
                        return
                    written.append(ino)
                    self.record(result="restored", value=brightness(), wanted=want, source=source, seconds=seconds,
                                write=len(written))
            await self.sleep(POLL)
        if not written:
            if disabled:
                self.record(result="skipped", reason="lighting disabled", wanted=want)
            else:
                self.record(result="timeout", wanted=want)

    async def run(self):
        if read(DMI) != "83E1":
            self.record(result="inactive", reason="not a first-generation Legion Go")
            return
        gap = self.gap()
        seen = brightness()
        self.record(result="watching", value=seen, steam=self.setting(),
                    lookup=steam_lookup() if self.setting is steam_setting else None)
        while True:
            now = self.gap()
            if now - gap > GAP:
                # Suspend clock jumped: we just thawed. The last sample was taken before the freeze.
                freeze = self.history[-1][0] if self.history else self.clock()
                tail = [[round(t - freeze, 1), b] for t, b in self.history if t >= freeze - 10]
                self.log(json.dumps(dict(event="wake", suspended=round(now - gap, 1), before_freeze=tail)))
                gap = now  # a suspend during after_wake shows up on the next pass
                await self.after_wake(freeze)
                self.history.clear()
                seen = brightness()
            else:
                gap = now
                value = brightness()
                if value != seen:
                    self.log(json.dumps(dict(event="brightness", value=value, previous=seen)))
                    seen = value
                self.history.append((self.clock(), value))
            await self.sleep(SAMPLE)


class Plugin:
    async def _main(self):
        status = os.path.join(decky.DECKY_PLUGIN_RUNTIME_DIR, "status.json")
        os.makedirs(decky.DECKY_PLUGIN_RUNTIME_DIR, exist_ok=True)
        self.restorer = Restorer(decky.logger.info, status)
        self.task = asyncio.get_event_loop().create_task(self.restorer.run())

    async def status(self):
        return getattr(self, "restorer", None) and self.restorer.last

    async def _unload(self):
        task = getattr(self, "task", None)
        if task:
            task.cancel()
