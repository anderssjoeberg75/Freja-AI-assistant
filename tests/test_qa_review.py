"""QA review test suite (senior-dev / QA pass).

Covers pure and near-pure logic across the backend with happy-path, edge-case and
error-handling cases. A few tests are marked xfail: they document bugs found during the
review that are tracked as GitHub issues, so the suite stays green while pinning the
*desired* behaviour for when each bug is fixed.
"""

import asyncio
import datetime

import pytest

from backend.database import get_db_connection


# ---------------------------------------------------------------------------
# tool_registry.weather_search.describe_weather_code
# ---------------------------------------------------------------------------
class TestDescribeWeatherCode:
    def test_known_code(self):
        from backend.services.tool_registry.weather_search import describe_weather_code
        assert describe_weather_code(0) == "Clear sky"
        assert describe_weather_code(95) == "Thunderstorm"

    def test_unknown_code_falls_back(self):
        from backend.services.tool_registry.weather_search import describe_weather_code, DEFAULT_WEATHER_DESCRIPTION
        assert describe_weather_code(123456) == DEFAULT_WEATHER_DESCRIPTION
        assert describe_weather_code(None) == DEFAULT_WEATHER_DESCRIPTION

    def test_float_code_matches_int_key(self):
        # Open-Meteo sometimes yields the code as a float; 0.0 must resolve like 0.
        from backend.services.tool_registry.weather_search import describe_weather_code
        assert describe_weather_code(0.0) == "Clear sky"



# ---------------------------------------------------------------------------
# tool_registry.Math_round (JS-compatible half-away-from-zero rounding)
# ---------------------------------------------------------------------------
class TestMathRound:
    def test_half_rounds_away_from_zero(self):
        from backend.services.tool_registry import Math_round
        assert Math_round(0.5) == 1
        assert Math_round(2.5) == 3       # Python's round() would give 2 (banker's rounding)
        assert Math_round(-0.5) == -1
        assert Math_round(-2.5) == -3

    def test_integers_and_none(self):
        from backend.services.tool_registry import Math_round
        assert Math_round(10) == 10
        assert Math_round(0) == 0
        assert Math_round(None) is None


# ---------------------------------------------------------------------------
# tool_registry.clean_schema — Gemini schema shaping
# ---------------------------------------------------------------------------
class TestCleanSchema:
    def test_upper_cases_types_and_recurses(self):
        from backend.services.tool_registry import clean_schema
        raw = {
            "type": "object",
            "title": "Foo",
            "properties": {
                "items": {"type": "array", "items": {"type": "string"}},
            },
        }
        out = clean_schema(raw)
        assert out["type"] == "OBJECT"
        assert "title" not in out
        assert out["properties"]["items"]["type"] == "ARRAY"
        assert out["properties"]["items"]["items"]["type"] == "STRING"

    def test_preserves_enum_and_description(self):
        from backend.services.tool_registry import clean_schema
        raw = {"type": "string", "enum": ["a", "b"], "description": "pick one"}
        out = clean_schema(raw)
        assert out["enum"] == ["a", "b"]
        assert out["description"] == "pick one"

    def test_non_dict_passthrough(self):
        from backend.services.tool_registry import clean_schema
        assert clean_schema("scalar") == "scalar"
        assert clean_schema(5) == 5




# ---------------------------------------------------------------------------
# auth middleware rate limiter
# ---------------------------------------------------------------------------
class TestAuthRateLimiter:
    @pytest.fixture(autouse=True)
    def _clean_state(self):
        from backend.middleware import auth
        auth._failed_attempts.clear()
        auth._locked_until.clear()
        yield
        auth._failed_attempts.clear()
        auth._locked_until.clear()

    def test_lockout_after_threshold(self):
        from backend.middleware import auth
        ip = "203.0.113.9"
        for _ in range(auth.FAILED_ATTEMPT_THRESHOLD):
            auth._record_failure(ip, "/api/x")
        assert auth._is_locked_out(ip) is True

    def test_below_threshold_not_locked(self):
        from backend.middleware import auth
        ip = "203.0.113.10"
        for _ in range(auth.FAILED_ATTEMPT_THRESHOLD - 1):
            auth._record_failure(ip, "/api/x")
        assert auth._is_locked_out(ip) is False

    def test_success_resets_failures(self):
        from backend.middleware import auth
        ip = "203.0.113.11"
        auth._record_failure(ip, "/api/x")
        auth._record_success(ip)
        assert ip not in auth._failed_attempts
        assert auth._is_locked_out(ip) is False

    def test_lockout_expires(self, monkeypatch):
        from backend.middleware import auth
        ip = "203.0.113.12"
        base = 1_000_000.0
        monkeypatch.setattr(auth.time, "time", lambda: base)
        for _ in range(auth.FAILED_ATTEMPT_THRESHOLD):
            auth._record_failure(ip, "/api/x")
        assert auth._is_locked_out(ip) is True
        # Jump past the lockout window -> unlocked and state cleared.
        monkeypatch.setattr(auth.time, "time", lambda: base + auth.LOCKOUT_SECONDS + 1)
        assert auth._is_locked_out(ip) is False


# ---------------------------------------------------------------------------
# tools.py permission gate + one-time grants
# ---------------------------------------------------------------------------
class TestToolAuthorization:
    def test_git_push_needs_fresh_grant_each_time(self):
        from backend.routes import tools
        tools.ONE_TIME_GRANTS.clear()
        # A push is never satisfied by the permanent allow-list.
        assert tools.is_tool_execution_authorized("codex_git_ops", {"action": "push"}) is False
        # Issue a one-time grant; it authorises exactly one push, then is consumed.
        key = tools._grant_key("codex_git_ops", {"action": "push"})
        import time as _t
        tools.ONE_TIME_GRANTS[key] = _t.time() + 60
        assert tools.is_tool_execution_authorized("codex_git_ops", {"action": "push"}) is True
        assert tools.is_tool_execution_authorized("codex_git_ops", {"action": "push"}) is False

    def test_grant_key_namespaces_push(self):
        from backend.routes import tools
        assert tools._grant_key("codex_git_ops", {"action": "push"}) == "codex_git_ops:push"
        # Every action-bearing tool call is namespaced by its action now, not just push - a
        # grant for one action (e.g. `status`) must not double as a grant for another
        # (`push`, or any other action of the same tool) it was never issued for.
        assert tools._grant_key("codex_git_ops", {"action": "status"}) == "codex_git_ops:status"
        assert tools._grant_key("get_weather", {}) == "get_weather"

    def test_ungated_tool_is_denied_not_allowed(self):
        """A tool without a permission key must fail CLOSED.

        This previously asserted the opposite - that a missing key meant "not gated,
        allow it". That contract turned an authoring slip into a security hole: two
        trainer tools were merged without a permission_key, and one of them
        (update_trainer_workout) edits the user's calendar, so it became callable with
        no permission check at all. Denying instead degrades to a confirmation prompt.
        """
        from backend.routes import tools
        assert tools.is_tool_permanently_allowed("some_unregistered_tool") is False

    def test_expired_grant_not_consumed(self):
        from backend.routes import tools
        import time as _t
        tools.ONE_TIME_GRANTS.clear()
        tools.ONE_TIME_GRANTS["get_weather"] = _t.time() - 1  # already expired
        assert tools.consume_one_time_grant("get_weather") is False


# ---------------------------------------------------------------------------
# database key aliasing + masking
# ---------------------------------------------------------------------------
class TestDatabaseKeys:
    def test_alias_round_trip(self):
        from backend.database import set_api_key, get_api_key
        # Writing the new name also writes the legacy alias, and vice versa.
        set_api_key("freja_google_calendar_client_id", "QA_alias_value")
        assert get_api_key("freja_google_calendar_client_id") == "QA_alias_value"
        assert get_api_key("google_calendar_client_id") == "QA_alias_value"  # legacy alias resolves

    def test_sensitive_values_are_masked(self):
        from backend.database import set_api_key, get_all_api_keys
        set_api_key("freja_qa_probe_secret", "supersecret123")
        allkeys = get_all_api_keys()
        assert allkeys.get("freja_qa_probe_secret") == "••••••••"

    def test_sensitive_values_can_be_unmasked(self):
        from backend.database import set_api_key, get_all_api_keys
        set_api_key("freja_qa_probe_secret", "supersecret123")
        allkeys = get_all_api_keys(unmask=True)
        assert allkeys.get("freja_qa_probe_secret") == "supersecret123"

    def test_access_token_is_masked_by_get_all_api_keys(self):
        # Documents the root cause behind the corrupt-token bug: the access token the HUD
        # needs for auth is masked here, so any client that mirrors /api/keys into
        # localStorage will overwrite its real token with bullets. Tracked as a GitHub issue.
        from backend.database import get_all_api_keys, get_api_key
        if not get_api_key("freja_access_token"):
            pytest.skip("no access token configured in this environment")
        assert get_all_api_keys().get("freja_access_token") == "••••••••"


# ---------------------------------------------------------------------------
# search_service.perform_search input handling
# ---------------------------------------------------------------------------
class TestPerformSearch:
    def test_empty_query_returns_empty_without_network(self):
        from backend.services.search_service import perform_search
        assert asyncio.run(perform_search("")) == []
        assert asyncio.run(perform_search("   ")) == []
        assert asyncio.run(perform_search(None)) == []


# ---------------------------------------------------------------------------
# REGRESSION TESTS — bugs found during the review, now fixed; these pin the behaviour
# ---------------------------------------------------------------------------
class _FakePage:
    """Stands in for a Playwright page so a run's cancellation can be observed."""
    def __init__(self):
        self.closed = False

    async def close(self):
        self.closed = True


class TestFixedBugs:
    def test_search_dedup_does_not_readmit_a_seen_link_via_title_fallback(self, monkeypatch):
        """A result whose link was already added must not slip back in under the title-fallback
        branch just because a later copy has a slightly different title (previously the elif
        fired for both link-less results AND already-seen links, since it only checked
        `if link and link not in seen_links` was False without distinguishing the two cases)."""
        from backend.services import search_service as ss

        dup = [
            {"title": "Original headline", "snippet": "a", "link": "https://example.com/x"},
            {"title": "Re-fetched headline", "snippet": "b", "link": "https://example.com/x"},
        ]
        monkeypatch.setattr(ss, "perform_ddg_lite_search", lambda q: dup)
        monkeypatch.setattr(ss, "perform_ddg_api_search", lambda q: [])
        monkeypatch.setattr(ss, "perform_ddg_html_search", lambda q: [])

        results, degraded = asyncio.run(ss.perform_search_detailed("query"))
        assert len(results) == 1
        assert degraded is False

    def test_search_reports_degraded_when_every_tier_errors(self, monkeypatch):
        """A genuinely empty result set (nothing found) must be distinguishable from every
        search tier having errored out - both previously collapsed to the same `[]`."""
        from backend.services import search_service as ss

        def _raise(q):
            raise RuntimeError("scraper broke")

        monkeypatch.setattr(ss, "perform_ddg_lite_search", _raise)
        monkeypatch.setattr(ss, "perform_ddg_api_search", _raise)
        monkeypatch.setattr(ss, "perform_ddg_html_search", _raise)

        results, degraded = asyncio.run(ss.perform_search_detailed("query"))
        assert results == []
        assert degraded is True

    def test_search_not_degraded_on_genuine_zero_results(self, monkeypatch):
        from backend.services import search_service as ss

        monkeypatch.setattr(ss, "perform_ddg_lite_search", lambda q: [])
        monkeypatch.setattr(ss, "perform_ddg_api_search", lambda q: [])
        monkeypatch.setattr(ss, "perform_ddg_html_search", lambda q: [])

        results, degraded = asyncio.run(ss.perform_search_detailed("query"))
        assert results == []
        assert degraded is False

    def test_google_calendar_sync_does_not_block_the_event_loop(self):
        """The sync task must yield to the loop rather than hold it with a blocking sleep."""
        from backend.routes.google_calendar import run_google_calendar_sync_task

        async def scenario():
            ticks = 0

            async def ticker():
                nonlocal ticks
                while True:
                    await asyncio.sleep(0.01)
                    ticks += 1

            ticker_task = asyncio.create_task(ticker())
            sync_task = asyncio.create_task(run_google_calendar_sync_task())
            try:
                # Sample while the sync is still inside its artificial start-up delay. A
                # blocking sleep there freezes the loop and the ticker cannot advance.
                await asyncio.sleep(0.3)
                return ticks
            finally:
                for task in (ticker_task, sync_task):
                    task.cancel()
                await asyncio.gather(ticker_task, sync_task, return_exceptions=True)

        assert asyncio.run(scenario()) >= 5

    def test_aborting_one_learning_run_leaves_others_alone(self):
        """Overlapping runs must not share an abort flag or close each other's page."""
        from backend.services.learning_service import LearningRun

        async def scenario():
            first, second = LearningRun(), LearningRun()
            first.page, second.page = _FakePage(), _FakePage()
            first.abort()
            await asyncio.sleep(0.01)   # let the page-close task run
            return first, second

        first, second = asyncio.run(scenario())
        assert first.aborted is True and first.page.closed is True
        assert second.aborted is False, "one run's abort must not leak into another run"
        assert second.page.closed is False, "abort must not close another run's page"

    def test_starting_a_learning_run_does_not_reset_an_active_one(self):
        """A second run starting must not clear the first run's abort flag."""
        from backend.services.learning_service import LearningRun
        first = LearningRun()
        first.abort()
        LearningRun()   # a second run starts while the first is still aborting
        assert first.aborted is True

    def test_cancel_learning_reaches_every_registered_run(self):
        from backend.services.learning_service import LearningRun, ACTIVE_RUNS, cancel_learning

        first, second = LearningRun(), LearningRun()
        ACTIVE_RUNS.update({first, second})
        try:
            cancel_learning()
            assert first.aborted is True and second.aborted is True
        finally:
            ACTIVE_RUNS.difference_update({first, second})

    def test_learning_run_is_unregistered_after_the_run(self):
        """A finished run must not linger in ACTIVE_RUNS, even when it raises."""
        from backend.services import learning_service
        from backend.services.learning_service import ACTIVE_RUNS, learn_topic_impl

        async def boom(topic, run, progress_callback=None):
            raise RuntimeError("scrape exploded")

        original = learning_service._learn_topic
        learning_service._learn_topic = boom
        try:
            before = set(ACTIVE_RUNS)
            with pytest.raises(RuntimeError):
                asyncio.run(learn_topic_impl("kaffe"))
            assert set(ACTIVE_RUNS) == before, "run must be unregistered even on failure"
        finally:
            learning_service._learn_topic = original


# ---------------------------------------------------------------------------
# settings.add_system_log & RotatingFileHandler
# ---------------------------------------------------------------------------
class TestSystemLogRotation:
    def test_log_file_handler_is_rotating_file_handler(self):
        import logging.handlers
        from backend.routes.settings import _file_handler, LOG_FILE_MAX_BYTES
        assert isinstance(_file_handler, logging.handlers.RotatingFileHandler)
        assert _file_handler.maxBytes == LOG_FILE_MAX_BYTES
        assert _file_handler.backupCount == 1

    def test_add_system_log_appends_to_queue_and_file(self, tmp_path, monkeypatch):
        import json
        import logging.handlers
        from backend.routes import settings

        temp_log = str(tmp_path / "test_sec.log")
        handler = logging.handlers.RotatingFileHandler(
            temp_log, maxBytes=100, backupCount=1, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(message)s"))

        monkeypatch.setattr(settings, "LOG_FILE", temp_log)
        monkeypatch.setattr(settings, "_file_handler", handler)

        settings.add_system_log("INFO", "Review test line 1")
        assert any(item["message"] == "Review test line 1" for item in settings.SYSTEM_LOGS)

        with open(temp_log, "r", encoding="utf-8") as f:
            lines = [json.loads(line) for line in f]
        assert lines[-1]["message"] == "Review test line 1"
        assert lines[-1]["level"] == "INFO"

    def test_log_rotation_on_max_bytes(self, tmp_path, monkeypatch):
        import os
        import logging.handlers
        from backend.routes import settings

        temp_log = str(tmp_path / "test_rot.log")
        handler = logging.handlers.RotatingFileHandler(
            temp_log, maxBytes=120, backupCount=1, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(message)s"))

        monkeypatch.setattr(settings, "LOG_FILE", temp_log)
        monkeypatch.setattr(settings, "_file_handler", handler)

        for i in range(5):
            settings.add_system_log("INFO", f"Message {i} " + "A" * 40)

        assert os.path.exists(temp_log)
        assert os.path.exists(temp_log + ".1")

