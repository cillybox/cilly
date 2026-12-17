"""Schedules: when each kind runs (a fake clock, in a set time zone), and the scheduler against the fake QEMU."""

import json
import os
import tempfile
import time
import unittest
from unittest import mock

from cilly import config as C
from cilly import schedules as SC

FAKE_BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_bin")


def local(y, mo, d, h, mi):
    return time.mktime((y, mo, d, h, mi, 0, 0, 0, -1))


def sched(**kw):
    s = {"id": "0123abcd", "name": "Digest", "agent": "89abcdef", "prompt": "Write the digest.", "kind": "daily", "at": "06:00",
         "enabled": True, "last_run": None, "created": "2026-01-01T00:00:00Z", "by": "you"}
    s.update(kw)
    return s


class InZone(unittest.TestCase):
    def setUp(self):
        self.tz = mock.patch.dict(os.environ, {"TZ": "Europe/Berlin"})
        self.tz.start()
        time.tzset()

    def tearDown(self):
        self.tz.stop()
        time.tzset()


class WhenTests(InZone):
    def test_daily_runs_at_the_local_time_across_a_month_end(self):
        s = sched()
        self.assertEqual(SC.next_run(s, local(2026, 1, 31, 7, 0)), local(2026, 2, 1, 6, 0))
        self.assertEqual(SC.next_run(s, local(2026, 1, 31, 5, 59)), local(2026, 1, 31, 6, 0))
        self.assertEqual(SC.next_run(s, local(2026, 12, 31, 6, 0)), local(2027, 1, 1, 6, 0))  # on the dot: that one is due now
        self.assertEqual(SC.slot(s, local(2026, 3, 1, 5, 0)), local(2026, 2, 28, 6, 0))

    def test_daily_keeps_its_local_time_when_the_clocks_change(self):
        s = sched()
        self.assertEqual(SC.iso(SC.next_run(s, local(2026, 3, 28, 7, 0))), "2026-03-29T04:00:00Z")  # summer time: UTC+2
        self.assertEqual(SC.iso(SC.next_run(s, local(2026, 3, 27, 7, 0))), "2026-03-28T05:00:00Z")
        self.assertEqual(SC.iso(SC.next_run(s, local(2026, 10, 24, 7, 0))), "2026-10-25T05:00:00Z")  # back to UTC+1

    def test_weekly_wraps_around_the_week(self):
        monday = sched(kind="weekly", day=0, at="09:00")
        self.assertEqual(SC.next_run(monday, local(2026, 2, 1, 10, 0)), local(2026, 2, 2, 9, 0))  # Sunday to Monday
        self.assertEqual(SC.next_run(monday, local(2026, 2, 2, 10, 0)), local(2026, 2, 9, 9, 0))  # just missed: next week
        self.assertEqual(SC.next_run(monday, local(2026, 2, 2, 8, 0)), local(2026, 2, 2, 9, 0))
        tuesday = sched(kind="weekly", day=1, at="18:30")
        self.assertEqual(SC.next_run(tuesday, local(2026, 2, 28, 12, 0)), local(2026, 3, 3, 18, 30))  # Saturday, over the month end
        self.assertEqual(SC.slot(tuesday, local(2026, 3, 2, 12, 0)), local(2026, 2, 24, 18, 30))

    def test_every_counts_from_when_it_was_made(self):
        start = SC.parse_iso("2026-01-01T00:00:00Z")
        s = sched(kind="every", hours=12)
        self.assertIsNone(SC.slot(s, start + 5 * 3600))
        self.assertEqual(SC.next_run(s, start + 5 * 3600), start + 12 * 3600)
        self.assertEqual(SC.slot(s, start + 13 * 3600), start + 12 * 3600)
        self.assertEqual(SC.next_run(s, start + 13 * 3600), start + 24 * 3600)

    def test_once(self):
        s = sched(kind="once", time="2026-02-01T17:00:00Z")
        t = SC.parse_iso(s["time"])
        self.assertEqual(SC.next_run(s, t - 60), t)
        self.assertFalse(SC.due(s, t - 60))
        self.assertTrue(SC.due(s, t + 3 * 86400))  # in the past and never ran: the panel was off, so it goes now
        s["last_run"] = SC.iso(t + 5)
        self.assertIsNone(SC.next_run(s, t + 60))
        self.assertFalse(SC.due(s, t + 60))
        with self.assertRaisesRegex(SC.ScheduleError, "passed"):
            SC.make({"agent": "89abcdef", "name": "x", "prompt": "y", "kind": "once", "date": "2026-02-01", "at": "18:00"}, t + 60)
        made = SC.make({"agent": "89abcdef", "name": "x", "prompt": "y", "kind": "once", "date": "2026-02-01", "at": "18:00"}, t - 60, sid="0123abcd")
        self.assertEqual(made["time"], "2026-02-01T17:00:00Z")  # 18:00 in Berlin

    def test_a_slot_runs_once_and_only_after_the_schedule_was_made_or_turned_on(self):
        s = sched(created="2026-02-01T09:00:00Z")  # 10:00 in Berlin, after the day's 06:00
        self.assertFalse(SC.due(s, local(2026, 2, 1, 12, 0)))
        self.assertTrue(SC.due(s, local(2026, 2, 2, 6, 0, )))
        s["last_run"] = SC.iso(local(2026, 2, 2, 6, 0) + 20)
        self.assertFalse(SC.due(s, local(2026, 2, 2, 23, 0)))
        self.assertTrue(SC.due(s, local(2026, 2, 5, 12, 0)))  # days later: the latest slot, once
        s["armed"] = SC.iso(local(2026, 2, 5, 11, 0))  # turned on again after that slot
        self.assertFalse(SC.due(s, local(2026, 2, 5, 12, 0)))
        s["enabled"] = False
        self.assertFalse(SC.due(s, local(2026, 2, 6, 7, 0)))
        self.assertIsNone(SC.next_run(s, local(2026, 2, 6, 7, 0)))

    def test_when_text(self):
        now = local(2026, 2, 1, 10, 0)
        self.assertEqual(SC.when_text(local(2026, 2, 1, 18, 0), now), "today at 18:00")
        self.assertEqual(SC.when_text(local(2026, 2, 2, 6, 5), now), "tomorrow at 06:05")
        self.assertEqual(SC.when_text(local(2026, 3, 9, 6, 0), now), "Mar 9 at 06:00")


class ProposalTests(InZone):
    NOW = SC.parse_iso("2026-02-01T10:00:00Z")

    def parse(self, doc):
        return SC.proposal(doc if isinstance(doc, str) else json.dumps(doc), self.NOW)

    def test_relative_and_absolute_times(self):
        self.assertEqual(self.parse({"when": "+12h", "prompt": "Check the heap."}), {"time": "2026-02-01T22:00:00Z", "prompt": "Check the heap."})
        self.assertEqual(self.parse({"when": "+45m", "prompt": "x"})["time"], "2026-02-01T10:45:00Z")
        self.assertEqual(self.parse({"when": "2026-02-02T08:00:00+01:00", "prompt": "x"})["time"], "2026-02-02T07:00:00Z")
        self.assertEqual(self.parse({"when": "+1h", "prompt": "line one\n\x1b[31mline two‮"})["prompt"], "line one\nline two")

    def test_refusals_say_why(self):
        for doc, why in [("not json", "JSON object"), ([1], "JSON object"), ({"when": "+721h", "prompt": "x"}, "30 days"),
                         ({"when": "2026-02-01T09:00:00Z", "prompt": "x"}, "passed"), ({"when": "+0m", "prompt": "x"}, "passed"),
                         ({"when": "2026-02-02T08:00:00", "prompt": "x"}, "UTC time"), ({"when": "tomorrow", "prompt": "x"}, "UTC time"),
                         ({"when": 5, "prompt": "x"}, "UTC time"), ({"when": "+1h"}, "empty"), ({"when": "+1h", "prompt": "  "}, "empty"),
                         ({"when": "+1h", "prompt": "x" * 4001}, "longer than 4000")]:
            with self.assertRaisesRegex(SC.ScheduleError, why, msg=doc):
                self.parse(doc)


class CheckTests(unittest.TestCase):
    def test_every_field_is_checked_on_load(self):
        SC.check(sched())
        for bad in [{"id": "XYZ"}, {"agent": "me"}, {"name": ""}, {"name": "x" * 61}, {"name": "a\x1bb"}, {"prompt": "x" * 4001},
                    {"kind": "hourly"}, {"at": "24:00"}, {"at": "6:00"}, {"kind": "weekly", "day": 7}, {"kind": "weekly", "day": True},
                    {"kind": "every", "hours": 0}, {"kind": "every", "hours": 169}, {"kind": "once"}, {"kind": "once", "time": "tomorrow"},
                    {"last_run": "now"}, {"enabled": 1}, {"by": ""}, {"by": "a\nb"}, {"error": 5}, {"created": None}]:
            with self.assertRaises(ValueError, msg=bad):
                SC.check(sched(**bad))
        SC.check(sched(kind="every", hours=168, at=None))

    def test_the_list_is_checked_with_the_config(self):
        cfg = C._merge(C.DEFAULT_CONFIG, {})
        cfg["schedules"] = [sched()]
        C.validate(cfg)
        for bad in ([sched(), sched()], [sched(id=f"{i:08x}") for i in range(51)], {"a": 1}, [sched(kind="x")]):
            cfg["schedules"] = bad
            with self.assertRaises(ValueError):
                C.validate(cfg)


class SchedulerTests(unittest.TestCase):
    """The scheduler's tick, run directly, against the fake QEMU."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        env = {"XDG_CONFIG_HOME": os.path.join(t, "cfg"), "XDG_DATA_HOME": os.path.join(t, "data"),
               "XDG_RUNTIME_DIR": os.path.join(t, "run"), "PATH": FAKE_BIN + os.pathsep + os.environ["PATH"], "FAKE_MEMOUT": "none"}
        os.makedirs(env["XDG_RUNTIME_DIR"])
        os.makedirs(os.path.join(env["XDG_CONFIG_HOME"], "cilly"))
        with open(os.path.join(env["XDG_CONFIG_HOME"], "cilly", "config.json"), "w") as f:
            json.dump({"tokens": {"bot": {"repos": ["me/repo"], "secret": {}}}, "vm": {"use_bwrap": "off"}}, f)
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()
        for f in os.listdir(FAKE_BIN):
            os.chmod(os.path.join(FAKE_BIN, f), 0o755)
        from cilly import vm as V
        from cilly.server import App
        open(os.path.join(V.images_dir(), "base-test.qcow2"), "w").close()
        self.tools = mock.patch.object(V, "detect_tools", lambda cfg: {
            "qemu": os.path.join(FAKE_BIN, "qemu-system-x86_64"), "qemu-img": os.path.join(FAKE_BIN, "qemu-img"),
            "bwrap": None, "virtiofsd": None, "xorriso": None, "kvm": True})
        self.tools.start()
        self.app = App(0)
        self.app.secrets.set_pasted("token:bot", "ghp_bot")
        self.app.secrets.set_pasted("agent:claude:CLAUDE_CODE_OAUTH_TOKEN", "sk-ant-oat-coding")
        c = self.app.api_create_agent({"name": "coder", "profile": "coding", "mode": "persistent", "repo": "me/repo"})
        self.ca = self.app.manager.get(c["id"])
        self.wait(lambda: self.ca.meta["state"] == "ready", "ready")

    def tearDown(self):
        self.app.manager.shutdown_all()
        self.tools.stop()
        self.env.stop()
        self.tmp.cleanup()

    def wait(self, cond, what, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return
            time.sleep(0.05)
        self.fail(f"timed out waiting for {what}")

    def add(self, **kw):
        body = {"agent": self.ca.id, "name": "Heap check", "prompt": "Check the heap again.", "kind": "every", "hours": 1, **kw}
        return next(s for s in self.app.api_schedule_add(body)["schedules"] if s["name"] == body["name"])

    def scheduled(self):
        return [t for t in self.ca.meta["tasks"] if t.get("schedule")]

    def test_a_due_schedule_starts_a_stopped_agent_and_queues_its_message(self):
        app, ca = self.app, self.ca
        app.api_agent_action(ca.id, "stop", {})
        self.wait(lambda: ca.meta["state"] == "stopped" and not ca.running, "stopped")
        s = self.add()
        due = SC.parse_iso(s["created"]) + 3600 + 5
        app.schedule_tick(due - 60)
        self.assertEqual(self.scheduled(), [])  # not yet
        app.schedule_tick(due)
        self.wait(lambda: self.scheduled() and self.scheduled()[0]["state"] == "done", "the scheduled task")
        t = self.scheduled()[0]
        self.assertEqual((t["schedule"], t["instructions"], t["continue"]), ("Heap check", "Check the heap again.", True))
        self.assertEqual(app._schedule(s["id"])["last_run"], SC.iso(due))
        for now in (due, due + 30, due + 1800):  # the same slot, at later ticks
            app.schedule_tick(now)
        self.assertEqual(len(self.scheduled()), 1)
        self.assertFalse(SC.due(next(x for x in C.load()["schedules"] if x["id"] == s["id"]), due + 1800))  # and after a restart
        app.schedule_tick(due + 3600)  # the next slot
        self.wait(lambda: len(self.scheduled()) == 2, "the next slot")

    def test_a_schedule_is_queued_behind_a_running_task(self):
        app, ca = self.app, self.ca
        app.api_agent_message(ca.id, {"instructions": "ignore the limit"})  # a task that runs until stopped
        self.wait(lambda: ca.meta["tasks"][-1]["state"] == "running", "running")
        s = self.add()
        app.schedule_tick(SC.parse_iso(s["created"]) + 3601)
        t = self.scheduled()[0]
        self.assertEqual(t["state"], "queued")  # never sent into the running task
        self.assertIn(t["id"], ca.public()["queue"])

    def test_once_turns_itself_off(self):
        app = self.app
        tomorrow = time.strftime("%Y-%m-%d", time.localtime(time.time() + 86400))
        s = self.add(kind="once", date=tomorrow, at="12:00")
        t = SC.parse_iso(s["time"])
        app.schedule_tick(t + 1)
        app.schedule_tick(t + 40)
        self.wait(lambda: self.scheduled(), "the message")
        self.assertEqual(len(self.scheduled()), 1)
        got = app._schedule(s["id"])
        self.assertEqual((got["enabled"], got["last_run"]), (False, SC.iso(t + 1)))
        from cilly.server import ApiError
        with self.assertRaisesRegex(ApiError, "passed"):
            app.api_schedule_action(s["id"], "enable")

    def test_a_missing_agent_turns_the_schedule_off(self):
        app = self.app
        app._add_schedule(sched(agent="deadbeef", created=SC.iso(time.time() - 3 * 86400)))
        app.schedule_tick()
        s = app._schedule("0123abcd")
        self.assertEqual((s["enabled"], s["error"]), (False, "its agent was deleted"))
        from cilly.server import ApiError
        with self.assertRaisesRegex(ApiError, "Pick an agent"):
            app.api_schedule_add({"agent": "deadbeef", "name": "x", "prompt": "y", "kind": "daily", "at": "06:00"})

    def test_an_agent_that_cant_start_says_why(self):
        from cilly.server import ApiError
        app, ca = self.app, self.ca
        app.api_agent_action(ca.id, "stop", {})
        self.wait(lambda: ca.meta["state"] == "stopped" and not ca.running, "stopped")
        s = self.add()
        with mock.patch.object(app, "api_agent_start", side_effect=ApiError("no VM image")):
            app.schedule_tick(SC.parse_iso(s["created"]) + 3601)
            with self.assertRaisesRegex(ApiError, "No VM image"):
                app.api_schedule_action(s["id"], "run-now")
        self.assertEqual(app._schedule(s["id"])["error"], "no VM image")
        self.assertEqual(ca.meta["error"], "The schedule Heap check couldn't send its message: no VM image")

    def test_routes_edit_run_now_enable_and_delete(self):
        app = self.app
        s = self.add(kind="daily", at="06:00")
        edited = app.api_schedule_edit(s["id"], {**s, "kind": "weekly", "day": 4, "name": "Friday check"})["schedules"][0]
        self.assertEqual((edited["kind"], edited["day"], edited["name"], edited["created"], edited["by"]), ("weekly", 4, "Friday check", s["created"], "you"))
        app.api_schedule_action(s["id"], "disable")
        self.assertIsNone(app.api_schedules({})["schedules"][0]["next_run"])
        app.api_schedule_action(s["id"], "run-now")  # runs even while off
        self.wait(lambda: self.scheduled(), "run now")
        self.assertEqual(self.scheduled()[0]["schedule"], "Friday check")
        app.api_schedule_action(s["id"], "enable")
        self.assertTrue(app._schedule(s["id"])["enabled"])
        app.api_schedule_action(s["id"], "delete")
        self.assertEqual(app.api_schedules({})["schedules"], [])

    def test_saving_settings_never_undoes_a_run(self):
        app = self.app
        page = app.api_settings_get({})["config"]  # the Settings page, loaded before the run
        s = self.add()
        app.schedule_tick(SC.parse_iso(s["created"]) + 3601)
        app.api_settings_put({"config": page})
        self.assertEqual([x["last_run"] for x in app.cfg()["schedules"]], [SC.iso(SC.parse_iso(s["created"]) + 3601)])

    def chat_status(self):
        return [e["text"] for e in self.app.manager.read_chat(self.ca.id)["events"] if e["k"] == "status"]

    def test_a_follow_up_the_agent_asks_for_waits_for_you(self):
        app, ca = self.app, self.ca
        self.assertIn("~/outbox/schedule.json", app.policy_for(ca)["claude_md"])
        app.api_agent_message(ca.id, {"instructions": 'write outbox schedule.json\n{"when": "+2h", "prompt": "Check the heap."}'})
        self.wait(lambda: any(i["kind"] == "schedule" for i in app.api_inbox({})["items"]), "the inbox item")
        it = next(i for i in app.api_inbox({})["items"] if i["kind"] == "schedule")
        self.assertEqual((it["agent"], it["text"]), (ca.id, "Check the heap."))
        self.assertAlmostEqual(SC.parse_iso(it["time"]), time.time() + 7200, delta=60)
        self.assertEqual(app.cfg()["schedules"], [])  # nothing without you
        app.api_agent_message(ca.id, {"instructions": "carry on"})  # the file is still there: read once
        self.wait(lambda: ca.meta["tasks"][-1]["state"] == "done", "the next task")
        time.sleep(0.3)
        self.assertEqual(len(ca.meta["schedule_proposals"]), 1)
        app.api_schedule_proposal(ca.id, it["id"], "approve", {"prompt": "Check the heap, please."})
        s = app.cfg()["schedules"][0]
        self.assertEqual((s["kind"], s["time"], s["by"], s["prompt"], s["enabled"]), ("once", it["time"], "coder", "Check the heap, please.", True))
        self.assertEqual([i for i in app.api_inbox({})["items"] if i["kind"] == "schedule"], [])
        from cilly.server import ApiError
        with self.assertRaises(ApiError):
            app.api_schedule_proposal(ca.id, it["id"], "approve", {})  # not twice

    def test_a_follow_up_that_doesnt_fit_is_refused_in_the_chat(self):
        app, ca = self.app, self.ca
        app.api_agent_message(ca.id, {"instructions": 'write outbox schedule.json\n{"when": "+900h", "prompt": "Later."}'})
        self.wait(lambda: any("refused" in t for t in self.chat_status()), "the refusal")
        self.assertIn("Follow-up in ~/outbox/schedule.json refused: \"when\" is more than 30 days ahead.", self.chat_status())
        from cilly.vm import VMError
        with mock.patch.object(app.manager, "read_file", side_effect=VMError("the VM said: larger than 65536 bytes")):
            app.after_task(ca, ca.meta["tasks"][-1]["id"])
        self.assertIn("Follow-up in ~/outbox/schedule.json refused: the file is larger than 64 KiB.", self.chat_status())
        self.assertNotIn("schedule_proposals", ca.meta)
        self.assertEqual([i for i in app.api_inbox({})["items"] if i["kind"] == "schedule"], [])


if __name__ == "__main__":
    unittest.main()
