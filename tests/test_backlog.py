"""An agent's backlog, on a plain meta dict."""

import unittest

from cilly import backlog as BL
from cilly.backlog import BacklogError

AID = "abcd1234"


class BacklogTests(unittest.TestCase):
    def setUp(self):
        self.meta = {"id": AID}

    def add(self, text):
        return BL.add(self.meta, text)["id"]

    def test_suggestions_are_proposed_once_and_need_approval(self):
        new = BL.propose(self.meta, ["Add dark mode.", "add  dark mode."])
        self.assertEqual(len(new), 1)  # the same wording only once
        self.assertEqual(BL.propose(self.meta, ["Add dark mode."]), [])
        self.assertEqual((self.meta.get("backlog", []), [n["text"] for n in self.meta["backlog_pending"]]), ([], ["Add dark mode."]))
        BL.decide(self.meta, new[0]["id"], True, "Add a dark theme.")
        item = self.meta["backlog"][0]
        self.assertEqual((item["text"], item["state"], item["task"], item["agent_id"], item["agent"]),
                         ("Add a dark theme.", "open", None, None, AID))
        with self.assertRaisesRegex(BacklogError, "already handled"):
            BL.decide(self.meta, new[0]["id"], True)
        n = BL.propose(self.meta, ["Keep this wording."])[0]
        BL.decide(self.meta, n["id"], True, "\u200b\u202e \u2028")  # an edit of nothing visible keeps the suggestion
        self.assertEqual(self.meta["backlog"][-1]["text"], "Keep this wording.")

    def test_states(self):
        iid = self.add("Fix the login timeout.")
        n = BL.set_state(self.meta, iid, "doing", task="feedf00d", agent_id=AID)
        self.assertEqual({k: n[k] for k in ("state", "task", "agent_id")}, {"state": "doing", "task": "feedf00d", "agent_id": AID})
        with self.assertRaises(BacklogError):
            BL.set_state(self.meta, iid, "closed")
        with self.assertRaises(BacklogError):
            BL.set_state(self.meta, "00000000", "done")
        BL.set_state(self.meta, iid, "open")
        self.assertEqual((self.meta["backlog"][0]["task"], self.meta["backlog"][0]["agent_id"]), (None, None))
        with self.assertRaises(BacklogError):
            BL.add(self.meta, "\u200b ")
        BL.remove(self.meta, iid)
        self.assertEqual(self.meta["backlog"], [])
        with self.assertRaises(BacklogError):
            BL.remove(self.meta, iid)

    def test_done_reports_wait_for_you_and_ignore_what_they_dont_know(self):
        a, b, c = (self.add(t) for t in ("one", "two", "three"))
        BL.set_state(self.meta, b, "doing", task="feedf00d", agent_id=AID)
        BL.set_state(self.meta, c, "done")
        hit = BL.done_reports(self.meta, [a, b, c, "00000000", "ABCDEF12", a + "0", "../x", 7, None])
        self.assertEqual(sorted(n["id"] for n in hit), sorted([a, b]))  # done stays done; unknown and malformed ids ignored
        states = {n["id"]: (n["state"], n["agent_id"]) for n in self.meta["backlog"]}
        self.assertEqual(states, {a: ("check", AID), b: ("check", AID), c: ("done", None)})
        self.assertEqual(BL.done_reports({"id": AID}, [a]), [])

    def test_caps(self):
        for i in range(BL.MAX_ITEMS):
            self.add(f"item {i}")
        with self.assertRaisesRegex(BacklogError, "at most 200"):
            self.add("one more")
        for i in range(3):
            BL.propose(self.meta, [f"idea {j}" for j in range(i * 20, i * 20 + 20)])
        self.assertEqual(len(self.meta["backlog_pending"]), BL.MAX_PENDING)
        nid = self.meta["backlog_pending"][0]["id"]
        with self.assertRaisesRegex(BacklogError, "at most"):
            BL.decide(self.meta, nid, True)
        self.assertIn(nid, [n["id"] for n in self.meta["backlog_pending"]])  # still waiting
        BL.decide(self.meta, nid, False)  # dismissing works when full
        self.assertEqual(len(BL.add({"id": AID}, "x" * 600)["text"]), BL.MAX_TEXT)

    def test_the_seen_list_is_capped(self):
        self.meta["backlog_seen"] = [f"{i:016x}" for i in range(BL.MAX_SEEN)]
        BL.propose(self.meta, ["new"])
        self.assertEqual(len(self.meta["backlog_seen"]), BL.MAX_SEEN)
        self.assertEqual(self.meta["backlog_seen"][0], f"{1:016x}")

    def test_a_hand_edited_backlog_is_checked(self):
        meta = {"id": AID, "backlog": [
            {"id": "00000001", "text": "fine", "state": "doing", "task": "feedf00d", "agent_id": AID},
            {"id": "00000002", "text": "odd \u202estate", "state": "approved", "task": "../x", "agent_id": 5},
            {"id": "nothex", "text": "dropped"}, {"id": "00000003", "text": "\u200b"}, "not an item"],
            "backlog_pending": [{"id": "00000004", "text": "idea", "state": "done"}],
            "backlog_seen": ["0123456789abcdef", "short", 5]}
        BL.clean(meta)
        self.assertEqual([(n["id"], n["text"], n["state"], n["task"], n["agent_id"]) for n in meta["backlog"]],
                         [("00000001", "fine", "doing", "feedf00d", AID), ("00000002", "odd state", "open", None, None)])
        self.assertEqual(meta["backlog_pending"], [{"id": "00000004", "text": "idea", "created": "", "agent": None}])
        self.assertEqual(meta["backlog_seen"], ["0123456789abcdef"])
        many = {"backlog": [{"id": f"{i:08x}", "text": f"n{i}"} for i in range(250)], "backlog_pending": "nonsense"}
        BL.clean(many)
        self.assertEqual((len(many["backlog"]), many["backlog"][0]["text"], many["backlog_pending"], many["backlog_seen"]), (200, "n50", [], []))

    def test_a_state_change_is_dated_and_a_bounce_counted(self):
        from unittest import mock
        iid = self.add("Fix the login timeout.")
        n = self.meta["backlog"][0]
        self.assertEqual((n["changed"], n["bounces"]), (n["created"], 0))
        with mock.patch.object(BL, "_now", lambda: "2026-12-20T10:00:00Z"):
            BL.set_state(self.meta, iid, "doing", task="feedf00d", agent_id=AID)
            self.assertEqual(n["changed"], "2026-12-20T10:00:00Z")
        with mock.patch.object(BL, "_now", lambda: "2026-12-21T10:00:00Z"):
            BL.set_state(self.meta, iid, "doing", task="feedf00d", agent_id=AID)
            self.assertEqual(n["changed"], "2026-12-20T10:00:00Z")  # the same state isn't a change
            BL.set_state(self.meta, iid, "open")
            BL.set_state(self.meta, iid, "doing", task="feedf00d", agent_id=AID)
            BL.done_reports(self.meta, [iid])
            BL.set_state(self.meta, iid, "open")  # from check, not doing: no bounce
        self.assertEqual((n["changed"], n["bounces"]), ("2026-12-21T10:00:00Z", 1))
        meta = {"backlog": [{"id": "00000001", "text": "old", "created": "2026-01-01T00:00:00Z", "bounces": -3},
                            {"id": "00000002", "text": "two", "changed": "2026-02-01T00:00:00Z", "bounces": 2}]}
        BL.clean(meta)
        self.assertEqual([(n["changed"], n["bounces"]) for n in meta["backlog"]], [("2026-01-01T00:00:00Z", 0), ("2026-02-01T00:00:00Z", 2)])

    def test_progress_counts_done_items_of_all(self):
        a, b = {"id": AID}, {"id": "bcde2345"}
        for t in ("one", "two", "three", "four"):
            BL.add(a, t)
        BL.add(b, "five")
        BL.propose(b, ["a suggestion"])  # not on the backlog until you add it
        BL.set_state(a, a["backlog"][0]["id"], "done")
        BL.set_state(a, a["backlog"][1]["id"], "doing")
        BL.done_reports(a, [a["backlog"][2]["id"]])  # says done, not confirmed
        BL.set_state(b, b["backlog"][0]["id"], "done")
        self.assertEqual(BL.progress([a, b]), {"done": 2, "total": 5})
        self.assertEqual(BL.progress([a]), {"done": 1, "total": 4})
        self.assertEqual(BL.progress([{"id": AID}]), {"done": 0, "total": 0})

    def test_the_backlog_in_claude_md(self):
        for i in range(35):
            self.add(f"item {i}\n# not a heading")
        ids = [n["id"] for n in self.meta["backlog"]]
        BL.set_state(self.meta, ids[0], "doing", task="feedf00d", agent_id=AID)
        BL.set_state(self.meta, ids[1], "done")
        md = BL.notes(self.meta)
        self.assertIn(f"- {ids[0]}: item 0 # not a heading (being worked on)", md)
        self.assertNotIn(ids[1], md)
        self.assertIn("- and 4 more", md)  # 34 open or doing, 30 listed
        self.assertNotIn("\n# not a heading", md)
        for s in ("# Your backlog", "~/outbox/backlog.md", "~/outbox/backlog-done.md", "the user confirms it"):
            self.assertIn(s, md)
        self.assertNotIn("- ", BL.notes({"id": AID}))  # nothing to list, only how to suggest


if __name__ == "__main__":
    unittest.main()
