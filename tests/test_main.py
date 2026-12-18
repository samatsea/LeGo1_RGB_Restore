import asyncio, importlib.util, unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "lego1_rgb_restore", Path(__file__).resolve().parent.parent / "main.py")
rr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rr)


class FakeLed:
    """Scripted LED: a list of (node inode or None, brightness, enabled) states, one per poll."""
    def __init__(self, states):
        self.states, self.i, self.writes = states, 0, []

    def cur(self):
        return self.states[min(self.i, len(self.states) - 1)]

    def node(self):
        return self.cur()[0]

    def brightness(self):
        return self.cur()[1]

    def read(self, path):
        return self.cur()[2]

    def write(self, value):
        self.writes.append((self.cur()[0], value))


def run_wake(states, history, freeze=100.0, setting=lambda: None):
    led = FakeLed(states)
    records = []
    clock = [0.0]

    async def sleep(_):
        led.i += 1
        clock[0] += rr.POLL

    r = rr.Restorer(lambda s: None, clock=lambda: 0.0, mono=lambda: clock[0], sleep=sleep, setting=setting)
    r.record = lambda **d: records.append(d)
    r.history.extend(history)
    with patch.object(rr, "node", led.node), patch.object(rr, "brightness", led.brightness), \
         patch.object(rr, "read", led.read), patch.object(rr, "write_brightness", led.write), \
         patch.object(rr.os, "access", return_value=True):
        asyncio.run(r.after_wake(freeze))
    return led.writes, records


LIT = [(90.0, 21), (94.0, 21), (98.4, 0), (99.5, 0)]  # Steam fade inside the last 5 s


class RingRestore(unittest.TestCase):
    def test_pre_fade_value_is_chosen(self):
        self.assertEqual(rr.desired_before(LIT, 100.0), 21)
        self.assertIsNone(rr.desired_before([(99.0, 21)], 100.0))

    def test_restores_new_node_after_lingering_old_node(self):
        states = [(1, 0, "true"), (None, None, None), (None, None, None), (2, 0, "true"), (2, 21, "true")]
        writes, records = run_wake(states, LIT)
        self.assertEqual(writes, [(1, 21), (2, 21)])
        self.assertEqual([r["result"] for r in records], ["restored", "restored"])

    def test_single_write_when_node_is_not_recreated(self):
        writes, records = run_wake([(5, 0, "true")] + [(5, 21, "true")] * 400, LIT)
        self.assertEqual(writes, [(5, 21)])

    def test_lights_off_before_sleep_are_left_off(self):
        writes, records = run_wake([(2, 0, "true")], [(90.0, 0), (99.0, 0)])
        self.assertEqual(writes, [])
        self.assertEqual(records[0]["reason"], "lights were off before sleep")

    def test_disabled_lighting_is_not_touched(self):
        writes, records = run_wake([(None, None, None), (2, 0, "false")], LIT)
        self.assertEqual((writes, records[0]["reason"]), ([], "lighting disabled"))

    def test_unreadable_old_node_waits_for_new_node(self):
        # At thaw the old node reads 0 and `enabled` cannot be read.
        states = [(1, 0, None), (None, None, None), (2, 0, "true"), (2, 21, "true")]
        writes, records = run_wake(states, LIT)
        self.assertEqual(writes, [(2, 21)])
        self.assertEqual(records[0]["result"], "restored")

    def test_already_lit_is_left_alone(self):
        writes, records = run_wake([(2, 30, "true")], LIT)
        self.assertEqual((writes, records[0]["reason"]), ([], "already lit"))

    def test_timeout_when_node_never_appears(self):
        writes, records = run_wake([(None, None, None)], LIT)
        self.assertEqual((writes, records[-1]["result"]), ([], "timeout"))

    def test_failed_write_is_recorded_once(self):
        led_states = [(None, None, None), (2, 0, "true")]
        def deny(_):
            raise PermissionError(13, "denied")
        led = FakeLed(led_states)
        records, clock = [], [0.0]
        async def sleep(_):
            led.i += 1; clock[0] += rr.POLL
        r = rr.Restorer(lambda s: None, mono=lambda: clock[0], sleep=sleep, setting=lambda: None)
        r.record = lambda **d: records.append(d)
        r.history.extend(LIT)
        with patch.object(rr, "node", led.node), patch.object(rr, "brightness", led.brightness), \
             patch.object(rr, "read", led.read), patch.object(rr, "write_brightness", deny), \
             patch.object(rr.os, "access", return_value=True):
            asyncio.run(r.after_wake(100.0))
        self.assertEqual([(x["result"], x["errno"]) for x in records], [("failed", 13)])


VDF = '''"UserLocalConfigStore"
{
	"LEDManager"
	{
		"Enabled"		"1"
		"Brightness"		"0.47999998927116394"
	}
}'''


class SteamSetting(unittest.TestCase):
    def test_parse_led_manager(self):
        enabled, slider = rr.parse_led_manager(VDF)
        self.assertTrue(enabled)
        self.assertAlmostEqual(slider, 0.48, places=5)
        self.assertIsNone(rr.parse_led_manager('"Other" { "Enabled" "1" }'))
        self.assertFalse(rr.parse_led_manager(VDF.replace('"1"', '"0"'))[0])

    def test_driver_value_matches_measurements(self):
        self.assertEqual(rr.driver_value(0.5), 21)   # slider 0.5 -> driver 21 (measured)
        self.assertEqual(rr.driver_value(0.48), 19)  # saved 0.48 -> Steam's fade started at 19 (measured)
        self.assertEqual(rr.driver_value(0.0), 0)

    def test_steam_setting_wins_over_bad_cache(self):
        # The driver cache can read 0 all session while the rings are lit.
        writes, records = run_wake([(2, 0, "true"), (2, 21, "true")], [(90.0, 0), (99.0, 0)],
                                   setting=lambda: (True, 0.5))
        self.assertEqual(writes, [(2, 21)])
        self.assertEqual(records[0]["source"], "steam")

    def test_steam_lighting_off_is_left_off(self):
        writes, records = run_wake([(2, 0, "true")], LIT, setting=lambda: (False, 0.5))
        self.assertEqual((writes, records[0]["reason"]), ([], "Steam ring lighting is off"))


class Loop(unittest.TestCase):
    def run_loop(self, gaps, wall):
        gaps, wall, seen = iter(gaps), iter(wall), []

        class Stop(Exception):
            pass

        def gap():
            try:
                return next(gaps)
            except StopIteration:
                raise Stop

        async def sleep(_):
            pass

        r = rr.Restorer(lambda s: None, clock=lambda: next(wall, 99.0), sleep=sleep, gap=gap,
                        setting=lambda: None)
        r.record = lambda **d: None

        async def after_wake(freeze):
            seen.append((freeze, list(r.history)))

        r.after_wake = after_wake
        with patch.object(rr, "read", return_value="83E1"), patch.object(rr, "brightness", return_value=21):
            with self.assertRaises(Stop):
                asyncio.run(r.run())
        return seen

    def test_suspend_gap_uses_last_pre_freeze_sample(self):
        seen = self.run_loop([5.0, 5.0, 5.01, 35.0, 35.0], [10.0, 10.5, 50.0])
        self.assertEqual(len(seen), 1)
        freeze, history = seen[0]
        self.assertEqual(freeze, 10.5)
        self.assertEqual(history, [(10.0, 21), (10.5, 21)])

    def test_small_clock_drift_is_not_a_wake(self):
        self.assertEqual(self.run_loop([5.0] + [5.0 + i * 0.01 for i in range(50)], []), [])


if __name__ == "__main__":
    unittest.main()
