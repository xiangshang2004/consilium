from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest

from consilium.mcp_server import ConsiliumDaemon
from consilium.wakeup import read_peer_seq, wait_for_doorbell


class StewardRoutingTests(unittest.TestCase):
    """One steward session per app: work never waits on a session that went away (11-30)."""

    def setUp(self) -> None:
        self.tmp_state = tempfile.mkdtemp(prefix="consilium-stw-st-", dir="/tmp")
        self.tmp_rv = tempfile.mkdtemp(prefix="consilium-stw-rv-", dir="/tmp")
        self._prev = {k: os.environ.get(k) for k in ("CONSILIUM_DRY_RUN", "CONSILIUM_DISABLE_LOCAL_QUOTA_SYNC", "CONSILIUM_SOCKET_FALLBACK_DIR")}
        os.environ["CONSILIUM_DRY_RUN"] = "1"
        os.environ["CONSILIUM_DISABLE_LOCAL_QUOTA_SYNC"] = "1"
        os.environ["CONSILIUM_SOCKET_FALLBACK_DIR"] = os.path.join(self.tmp_rv, "sock")
        self.daemon = ConsiliumDaemon(home_dir=self.tmp_state, rendezvous_dir=self.tmp_rv, host="127.0.0.1", port=0)
        self.store = self.daemon.dispatcher.store

    def tearDown(self) -> None:
        self.daemon.stop()
        for k, v in self._prev.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp_state, ignore_errors=True)
        shutil.rmtree(self.tmp_rv, ignore_errors=True)

    def _call(self, name: str, **args):
        return self.daemon.dispatcher.handle_payload(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
        )["result"]

    def _tool(self, name: str, **args):
        res = self._call(name, **args)
        self.assertFalse(res.get("isError"), res)
        return res["structuredContent"]

    def _sql(self, sql: str, *params) -> None:
        conn = sqlite3.connect(self.store.db_path)
        try:
            conn.execute(sql, params)
            conn.commit()
        finally:
            conn.close()

    def _age_session(self, label: str, hours: float = 2.0) -> None:
        old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - hours * 3600))
        self._sql("UPDATE sessions SET last_seen_at = ? WHERE session_label = ?", old, label)

    def _age_tasks(self, mission_id: str, hours: float = 2.0) -> None:
        ms = (time.time() - hours * 3600) * 1000.0
        old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - hours * 3600))
        self._sql("UPDATE tasks SET dispatched_at_ms = ?, created_at = ? WHERE mission_id = ?", ms, old, mission_id)
        self._sql("UPDATE events SET created_at = ? WHERE mission_id = ?", old, mission_id)

    def _icml_mission(self, n: int = 3, owner: str = "icml-review") -> dict:
        """A Claude session creates a mission and queues work for its own app (the 11-23 setup)."""
        created = self._tool(
            "consilium_create_mission", title="ICML 审核", goal="审稿", coordinator_peer="claude",
            owner_session=owner, tier="deep",
            tasks=[{"assignee_peer": "claude", "prompt": f"第 {i} 条：" + "长" * 5000} for i in range(n)],
        )
        return created

    # -- routing --------------------------------------------------------------

    def test_owner_session_keeps_its_work_until_it_goes_offline(self) -> None:
        m = self._icml_mission()
        mid = m["mission"]["mission_id"]
        self.assertEqual(m["mission"]["tier"], "deep")
        steward = self._tool("consilium_pickup_inbox", peer_id="claude", session_label="claude-standby")
        self.assertEqual((steward["scope"], steward["is_steward"]), ("steward", True))
        self.assertEqual(steward["claimed_tasks"], [], "the owner is live; the steward leaves it alone")
        self.assertEqual(steward["left_for_other_sessions"], 3)

        # The owner session is archived: nothing heard from it for two hours.
        self._age_session("icml-review")
        overview = {o["peer_id"]: o for o in self._tool("consilium_status")["stewards"]}["claude"]
        self.assertEqual((overview["queued"], overview["orphaned"]), (3, 3))
        self.assertTrue(overview["attention"])
        self.assertEqual(overview["orphaned_groups"][0]["from_session"], "icml-review")
        self.assertEqual(overview["orphaned_groups"][0]["mission_id"], mid)

        got = self._tool("consilium_pickup_inbox", peer_id="claude", session_label="claude-standby", detail="summary")
        self.assertEqual(len(got["claimed_tasks"]), 3)
        self.assertTrue(all(t["orphaned_from"] == "icml-review" for t in got["claimed_tasks"]))
        self.assertTrue(all(t["summary_only"] and t["prompt_chars"] > 5000 for t in got["claimed_tasks"]))

    def test_ten_minutes_of_silence_hands_work_to_the_steward(self) -> None:
        self._icml_mission(n=1)
        self._age_session("icml-review", hours=5 / 60)
        self.assertEqual(self._tool("consilium_pickup_inbox", peer_id="claude", session_label="claude-standby")["claimed_tasks"], [])
        self._age_session("icml-review", hours=11 / 60)
        got = self._tool("consilium_pickup_inbox", peer_id="claude", session_label="claude-standby")
        self.assertEqual(len(got["claimed_tasks"]), 1)

    def test_unrouted_peer_work_falls_to_the_steward_after_the_stale_window(self) -> None:
        created = self._tool("consilium_create_mission", title="无人负责", goal="x", coordinator_peer="claude",
                             tasks=[{"assignee_peer": "claude", "prompt": "做点事"}])
        mid = created["mission"]["mission_id"]
        fresh = self._tool("consilium_pickup_inbox", peer_id="claude", session_label="claude-standby")
        self.assertEqual(fresh["claimed_tasks"], [])
        self._age_tasks(mid)
        late = self._tool("consilium_pickup_inbox", peer_id="claude", session_label="claude-standby")
        self.assertEqual([t["prompt"] for t in late["claimed_tasks"]], ["做点事"])
        self.assertEqual(late["claimed_tasks"][0]["orphaned_from"], "@unrouted")

    def test_other_sessions_never_take_work_routed_to_a_live_session(self) -> None:
        self._icml_mission(n=2)
        other = self._tool("consilium_pickup_inbox", peer_id="claude", session_label="someone-else", scope="all")
        self.assertEqual(other["claimed_tasks"], [])
        own = self._tool("consilium_pickup_inbox", peer_id="claude", session_label="icml-review", scope="session")
        self.assertEqual(len(own["claimed_tasks"]), 2)

    # -- narrow and bounded pickups ------------------------------------------

    def test_task_ids_claim_only_those_and_budget_cuts_to_summaries(self) -> None:
        m = self._icml_mission(n=29, owner="")
        self._age_tasks(m["mission"]["mission_id"])
        ids = [t["task_id"] for t in m["tasks"][:3]]
        got = self._tool("consilium_pickup_inbox", peer_id="claude", session_label="claude-standby", task_ids=ids)
        self.assertEqual(sorted(t["task_id"] for t in got["claimed_tasks"]), sorted(ids))
        queued = self._tool("consilium_status")["stewards"][0]
        self.assertEqual({o["peer_id"]: o["queued"] for o in self._tool("consilium_status")["stewards"]}["claude"], 26)
        del queued

        # Everything else at once: the reply stays bounded and says how to read one in full.
        rest = self._tool("consilium_pickup_inbox", peer_id="claude", session_label="claude-standby", limit=100)
        self.assertEqual(len(rest["claimed_tasks"]), 26)
        self.assertTrue(rest["truncated"])
        import json
        self.assertLess(len(json.dumps(rest, ensure_ascii=False)), 120000)
        cut = [t for t in rest["claimed_tasks"] if t.get("summary_only")]
        self.assertTrue(cut)
        full = self._tool("consilium_get_task", task_id=cut[0]["task_id"])["task"]
        self.assertGreater(len(full["prompt"]), 5000)
        self.assertEqual(full["status"], "claimed")

    # -- hand-over -------------------------------------------------------------

    def test_assign_hands_a_claimed_task_to_another_session_silently(self) -> None:
        m = self._icml_mission(n=2, owner="")
        self._age_tasks(m["mission"]["mission_id"])
        picked = self._tool("consilium_pickup_inbox", peer_id="claude", session_label="claude-standby")
        first = picked["claimed_tasks"][0]
        res = self._tool("consilium_assign", peer_id="claude", actor_session="claude-standby",
                         task_ids=[first["task_id"]], session_label="worker-a", ring=False)
        self.assertEqual(res["assigned"], [first["task_id"]])
        task = self._tool("consilium_get_task", task_id=first["task_id"])["task"]
        self.assertEqual((task["status"], task["assigned_session"]), ("queued", "worker-a"))
        self.assertEqual(task["attempt_history"][-1]["attempt_id"], first["attempt_id"])
        # The old attempt can no longer write.
        late = self._call("consilium_complete_task", task_id=first["task_id"], peer_id="claude",
                          attempt_id=first["attempt_id"], result_summary="迟到")
        self.assertTrue(late.get("isError"))
        # worker-a was just named, so it counts as live: the steward leaves the task alone.
        again = self._tool("consilium_pickup_inbox", peer_id="claude", session_label="claude-standby",
                           task_ids=[first["task_id"]])
        self.assertEqual(again["claimed_tasks"], [])
        mine = self._tool("consilium_pickup_inbox", peer_id="claude", session_label="worker-a", scope="session")
        self.assertEqual([t["task_id"] for t in mine["claimed_tasks"]], [first["task_id"]])

    def test_assign_changes_steward_and_mission_owner(self) -> None:
        self._tool("consilium_assign", peer_id="claude", steward_label="claude-butler")
        over = {o["peer_id"]: o for o in self._tool("consilium_status")["stewards"]}["claude"]
        self.assertEqual((over["steward_label"], over["steward_registered"]), ("claude-butler", True))
        old = self._call("consilium_pickup_inbox", peer_id="claude", session_label="claude-standby", scope="steward")
        self.assertTrue(old.get("isError"), "only the registered steward may use the steward scope")

        m = self._icml_mission(n=1)
        mid = m["mission"]["mission_id"]
        self._tool("consilium_assign", peer_id="claude", mission_id=mid, owner_session="")
        got = self._tool("consilium_pickup_inbox", peer_id="claude", session_label="claude-butler")
        self.assertEqual(len(got["claimed_tasks"]), 1, "owner cleared: the conversation is the steward's")

    def test_requeue_can_skip_the_doorbell(self) -> None:
        m = self._icml_mission(n=1, owner="")
        self._age_tasks(m["mission"]["mission_id"])
        t = self._tool("consilium_pickup_inbox", peer_id="claude", session_label="claude-standby")["claimed_tasks"][0]
        res = self._tool("consilium_requeue_task", task_id=t["task_id"], peer_id="claude", ring=False)
        self.assertEqual(res["delivery"].get("rang"), False)

    def test_dispatch_to_a_session_passes_a_message(self) -> None:
        mid = self._icml_mission(n=0)["mission"]["mission_id"]
        sent = self._tool("consilium_dispatch_task", mission_id=mid, assignee_peer="chatgpt",
                          prompt="请转告：数据已更新", session_label="codex-icml", sender_session="claude-standby")
        self.assertEqual(sent["task"]["assigned_session"], "codex-icml")
        # Nobody named codex-icml has been seen on chatgpt yet: the message waits for Codex's steward.
        got = self._tool("consilium_pickup_inbox", peer_id="chatgpt", session_label="chatgpt-standby")
        self.assertEqual([x["prompt"] for x in got["claimed_tasks"]], ["请转告：数据已更新"])
        self.assertEqual(got["claimed_tasks"][0]["orphaned_from"], "codex-icml")

    def _labels(self, peer: str) -> set:
        conn = sqlite3.connect(self.store.db_path)
        try:
            return {r[0] for r in conn.execute("SELECT session_label FROM sessions WHERE peer_id = ?", (peer,))}
        finally:
            conn.close()

    def test_a_reply_from_another_app_is_not_filed_under_the_coordinator(self) -> None:
        # 12-02: Antigravity's receipts on a Claude-coordinated mission put "antigravity-standby"
        # in Claude's session list, where "设为管家" would have made it Claude's steward.
        mid = self._icml_mission(n=0)["mission"]["mission_id"]
        self._tool("consilium_dispatch_task", mission_id=mid, assignee_peer="claude",
                   prompt="回执：已部署", sender_session="antigravity-standby")
        self.assertNotIn("antigravity-standby", self._labels("claude"))
        self.assertIn("antigravity-standby", self._labels("antigravity"))

        self._tool("consilium_dispatch_task", mission_id=mid, assignee_peer="claude",
                   prompt="回执：复核完", sender_session="gemini-itc", sender_peer="antigravity")
        self.assertIn("gemini-itc", self._labels("antigravity"))
        # Known label, no peer given: stays with the app that already has it.
        self._tool("consilium_dispatch_task", mission_id=mid, assignee_peer="claude",
                   prompt="回执：再补一句", sender_session="gemini-itc")
        self.assertNotIn("gemini-itc", self._labels("claude"))

    def test_the_coordinators_own_new_session_is_still_recorded(self) -> None:
        mid = self._icml_mission(n=0)["mission"]["mission_id"]
        self._tool("consilium_dispatch_task", mission_id=mid, assignee_peer="chatgpt",
                   prompt="请复核", sender_session="claude-icml-lead")
        self.assertIn("claude-icml-lead", self._labels("claude"))

    def test_reaper_wakes_the_steward_once_for_new_orphans(self) -> None:
        self._icml_mission(n=2)
        self.assertEqual(self.daemon.check_orphans(), [])
        self._age_session("icml-review")
        self.assertEqual(self.daemon.check_orphans(), ["claude"])
        self.assertEqual(self.daemon.check_orphans(), [], "same orphans: no second ring")

    def test_handing_tasks_back_to_the_steward(self) -> None:
        m = self._icml_mission(n=1)
        tid = m["tasks"][0]["task_id"]
        self._tool("consilium_assign", peer_id="claude", task_ids=[tid], session_label="")
        got = self._tool("consilium_pickup_inbox", peer_id="claude", session_label="claude-standby")
        self.assertEqual([t["task_id"] for t in got["claimed_tasks"]], [tid])

    # -- waking ----------------------------------------------------------------

    def test_steward_waiter_sleeps_through_work_routed_to_a_live_session(self) -> None:
        self.store.sync_peer_seq("claude")
        self.assertEqual(read_peer_seq(self.tmp_rv, "claude")["steward_label"], "claude-standby")
        result = {}

        def wait() -> None:
            result.update(wait_for_doorbell(store=None, rendezvous_dir=self.tmp_rv, peer_id="claude",
                                            timeout_sec=1.5, session_label="claude-standby"))

        th = threading.Thread(target=wait, daemon=True)
        th.start()
        time.sleep(0.2)
        self._icml_mission(n=1)
        th.join(timeout=3)
        self.assertEqual((result["woke"], result["scope"]), (False, "steward"))
        mine = wait_for_doorbell(store=None, rendezvous_dir=self.tmp_rv, peer_id="claude",
                                 timeout_sec=0.3, session_label="icml-review", scope="session")
        self.assertTrue(mine["woke"])


if __name__ == "__main__":
    unittest.main()
