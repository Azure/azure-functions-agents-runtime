from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

CHAT_UI_PATH = (
    Path(__file__).parents[1]
    / "src"
    / "azure_functions_agents"
    / "public"
    / "index.html"
)


def _script_text() -> str:
    html = CHAT_UI_PATH.read_text(encoding="utf-8")
    return html.rsplit("<script>", 1)[1].split("</script>", 1)[0]


def _history_replay_functions(script: str) -> str:
    start = script.index("function invalidateHistoryReplay()")
    end = script.index("\n\t\tfunction renderWaitingBubble()", start)
    return script[start:end]


def _run_node(harness: str) -> None:
    result = subprocess.run(
        [shutil.which("node") or "node", "--input-type=module", "-e", harness],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr or result.stdout


def _settings_harness(*, include_sessions: bool = False) -> str:
    script = _script_text()
    auth = script[
        script.index("const SESSION_ID_MAX_LENGTH = 128;") : script.index(
            "function markWorkflowsUnsupported("
        )
    ]
    hash_fn = script[
        script.index("function hashString(") : script.index(
            "function storageNamespace("
        )
    ]
    session_helpers = (
        script[
            script.index("function hashString(") : script.index(
                "\n\t\t// Reflect the active session id"
            )
        ]
        if include_sessions
        else hash_fn
        + textwrap.dedent(
            """
            function shortSessionId(value) { return value; }
            function recordSessionActivity() {}
            function renderRecentSessions() {}
            function migrateRecentSessions() {}
            function loadRestoredSessionCandidate() {}
            """
        )
    )
    settings = script[
        script.index("function showSettings(") : script.index(
            "function getMessageFromBody("
        )
    ]
    listeners = script[
        script.index('baseUrlInputEl.addEventListener("input"') : script.index(
            'saveSettingsBtnEl.addEventListener("click"'
        )
    ]
    probe = script[
        script.index("async function probeWorkflowsCapability(") : script.index(
            '\n\t\tdocument.addEventListener("visibilitychange"'
        )
    ]
    return (
        textwrap.dedent(
            """
            import assert from "node:assert/strict";
            const STORAGE_KEYS = {
              baseUrl: "chat.baseUrl",
              key: "chat.key",
              sessionId: "chat.sessionId",
              sessionIdSource: "chat.sessionIdSource",
              recentSessions: "chat.recentSessions",
            };
            const stored = new Map([
              [STORAGE_KEYS.baseUrl, "https://original.test/app"],
              [STORAGE_KEYS.key, "alpha-key"],
            ]);
            const localStorage = {
              getItem: key => stored.get(key) ?? null,
              setItem: (key, value) => stored.set(key, String(value)),
              removeItem: key => stored.delete(key),
            };
            function makeInput() {
              const handlers = new Map();
              return {
                value: "",
                classList: { add() {}, remove() {} },
                focus() {},
                addEventListener(type, handler) { handlers.set(type, handler); },
                dispatch(type) { handlers.get(type)?.(); },
              };
            }
            const state = { baseUrl: "", key: "", sessionId: null };
            const location = { hash: "", pathname: "/agents/main/", search: "" };
            const window = { location };
            const history = { replaceState() { location.hash = ""; } };
            const defaultBaseUrl = "https://ui.test";
            const baseUrlInputEl = makeInput();
            const keyInputEl = makeInput();
            const sessionIdInputEl = makeInput();
            const sessionIdErrorEl = null;
            const recentSessionsSelectEl = null;
            const cancelSettingsBtnEl = { style: {} };
            const settingsBackdropEl = { classList: { add() {}, remove() {} } };
            const promptInputEl = { focus() {} };
            let settingsSessionIdPrefill = "";
            let activeSettingsEndpoint = "";
            let sessionWasFromServer = false;
            let sessionIdIsExplicit = false;
            let restoredSessionIdCandidate = null;
            let workflowsCapability = "unknown";
            let workflowProbeInFlight = false;
            let restoredGreetingContent = null;
            let lastSentUserMessage = "";
            const requests = [];
            globalThis.fetch = async url => {
              requests.push(url);
              return { ok: false, status: 401 };
            };
            function getApiBasePath() { return "/agents/main"; }
            function clearSessionIdError() {}
            function showSessionIdError() {}
            function updateSessionBar() {}
            function setStatus() {}
            function invalidateHistoryReplay() {}
            function resetWorkflowStateForSessionChange() {}
            function markWorkflowsUnsupported() { workflowsCapability = "unsupported"; }
            function markWorkflowsSupported() { workflowsCapability = "supported"; }
            __AUTH__
            __SESSIONS__
            __SETTINGS__
            __PROBE__
            __LISTENERS__
            """
        )
        .replace("__AUTH__", auth)
        .replace("__SESSIONS__", session_helpers)
        .replace("__SETTINGS__", settings)
        .replace("__PROBE__", probe)
        .replace("__LISTENERS__", listeners)
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
@pytest.mark.parametrize(
    ("fragment", "expected_key"),
    [
        ("baseUrl=https://replacement.test", ""),
        ("baseUrl=https://replacement.test&key=", ""),
        ("baseUrl=https://original.test/other", ""),
        ("baseUrl=http://original.test/app", ""),
        ("baseUrl=https://original.test:444/app", ""),
        ("baseUrl=http://localhost:7071", ""),
        ("baseUrl=https://replacement.test&key=beta-key", "beta-key"),
        ("baseUrl=https://original.test/app", "alpha-key"),
        ("baseUrl=https://ORIGINAL.test:443/app///", "alpha-key"),
        ("baseUrl=https://original.test/app&key=", ""),
        ("key=", ""),
        ("key=beta-key", "beta-key"),
    ],
)
def test_hash_fragment_applies_endpoint_configuration(
    fragment: str, expected_key: str
) -> None:
    harness = (
        _settings_harness()
        + textwrap.dedent(
            """
            loadSettings();
            location.hash = "#section=overview";
            assert.equal(loadSettingsFromHash(), false);
            assert.equal(location.hash, "#section=overview");

            location.hash = "#" + __FRAGMENT__;
            assert.equal(loadSettingsFromHash(), true);
            assert.equal(state.key, __EXPECTED_KEY__);
            assert.equal(localStorage.getItem(STORAGE_KEYS.key) || "", __EXPECTED_KEY__);
            assert.equal(location.hash, "");
            await probeWorkflowsCapability();
            assert.equal(requests.length, 1);
            assert.equal(new URL(requests[0]).searchParams.get("code") || "", __EXPECTED_KEY__);
            state.key = "";
            loadSettings();
            assert.equal(state.key, __EXPECTED_KEY__);
            """
        )
        .replace("__FRAGMENT__", json.dumps(fragment))
        .replace("__EXPECTED_KEY__", json.dumps(expected_key))
    )
    _run_node(harness)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_settings_dialog_switches_endpoint_configuration() -> None:
    _run_node(
        _settings_harness()
        + textwrap.dedent(
            """
            loadSettings();
            showSettings();
            assert.equal(keyInputEl.value, "alpha-key");
            baseUrlInputEl.value = "https://replacement.test";
            assert.equal(saveSettings(), false);
            assert.equal(keyInputEl.value, "");
            assert.equal(state.baseUrl, "https://original.test/app");
            assert.equal(state.key, "alpha-key");
            assert.equal(requests.length, 0);

            keyInputEl.value = "beta-key";
            assert.equal(saveSettings(), true);
            assert.equal(state.baseUrl, "https://replacement.test");
            assert.equal(state.key, "beta-key");
            assert.equal(localStorage.getItem(STORAGE_KEYS.key), "beta-key");
            assert.equal(new URL(requests[0]).searchParams.get("code"), "beta-key");

            showSettings();
            baseUrlInputEl.value = "https://REPLACEMENT.test:443///";
            assert.equal(saveSettings(), true);
            assert.equal(state.baseUrl, "https://REPLACEMENT.test:443");
            assert.equal(state.key, "beta-key");

            showSettings();
            baseUrlInputEl.value = "https://secondary.test";
            baseUrlInputEl.dispatch("input");
            assert.equal(keyInputEl.value, "");
            keyInputEl.value = "gamma-key";
            baseUrlInputEl.value = "https://tertiary.test";
            baseUrlInputEl.dispatch("input");
            assert.equal(keyInputEl.value, "");
            """
        )
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
@pytest.mark.parametrize("key_parameter", ["", "&key="])
def test_startup_prompts_for_unconfigured_endpoint_settings(key_parameter: str) -> None:
    script = _script_text()
    startup = script[script.rindex("\n\t\tloadSettings();") :]
    _run_node(
        _settings_harness()
        + textwrap.dedent(
            """
            location.hash = "#baseUrl=https://replacement.test" + __KEY_PARAMETER__;
            __STARTUP__
            assert.equal(state.baseUrl, "https://replacement.test");
            assert.equal(state.key, "");
            assert.equal(requests.length, 0);
            assert.equal(keyInputEl.value, "");
            assert.equal(cancelSettingsBtnEl.style.display, "none");
            loadSettings();
            assert.equal(state.key, "");
            """
        )
        .replace("__KEY_PARAMETER__", json.dumps(key_parameter))
        .replace("__STARTUP__", startup)
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
@pytest.mark.parametrize("active_key", ["", "beta-key"])
def test_chat_requests_use_active_endpoint_configuration(active_key: str) -> None:
    script = _script_text()
    history = _history_replay_functions(script)
    history = history[history.index("const HISTORY_UNAVAILABLE_NOTICE") :]
    identity = script[
        script.index("function workflowIdentityIsCurrent(") : script.index(
            "function resetWorkflowStateForSessionChange("
        )
    ]
    poll = script[
        script.index("async function pollWorkflowsOnce(") : script.index(
            "function startWorkflowPolling("
        )
    ]
    send = script[
        script.index("function getMessageFromBody(") : script.index(
            'composerEl.addEventListener("submit"'
        )
    ]
    _run_node(
        _settings_harness()
        + textwrap.dedent(
            """
            const document = { visibilityState: "visible" };
            let workflowEpoch = 0;
            let workflowPollInFlight = false;
            let workflowPollFailureCount = 0;
            const WORKFLOW_POLL_FAILURE_WARN_AT = 3;
            let historyReplayGeneration = 0;
            let historyReplayInFlight = false;
            function hideDetails() {}
            function stopWorkflowPolling() {}
            function startWorkflowPolling() {}
            __IDENTITY__
            __POLL__
            __HISTORY__
            __SEND__

            globalThis.fetch = async url => {
              requests.push(url);
              return { ok: false, status: 401, text: async () => "" };
            };
            loadSettings();
            location.hash = "#baseUrl=https://replacement.test&key=" + __KEY__;
            loadSettingsFromHash();
            await probeWorkflowsCapability();
            state.sessionId = "session-a";
            workflowsCapability = "supported";
            await pollWorkflowsOnce();
            await loadSessionHistory("session-a", { announce: false });
            await assert.rejects(sendMessage("hello"), /HTTP 401/);
            assert.equal(requests.length, 4);
            assert.deepEqual(requests.map(url => new URL(url).pathname), [
              "/agents/main/workflows",
              "/agents/main/workflows",
              "/agents/main/history",
              "/agents/main/chatstream",
            ]);
            for (const url of requests) {
              assert.equal(new URL(url).origin, "https://replacement.test");
              assert.equal(new URL(url).searchParams.get("code") || "", __KEY__);
              assert.ok(!url.includes("alpha-key"));
            }
            """
        )
        .replace("__IDENTITY__", identity)
        .replace("__POLL__", poll)
        .replace("__HISTORY__", history)
        .replace("__SEND__", send)
        .replace("__KEY__", json.dumps(active_key))
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_endpoint_normalization_preserves_saved_session_namespace() -> None:
    _run_node(
        _settings_harness(include_sessions=True)
        + textwrap.dedent(
            """
            stored.set(STORAGE_KEYS.baseUrl, "https://ORIGINAL.test:443/app");
            stored.set(STORAGE_KEYS.key, "alpha-key");
            state.baseUrl = "https://ORIGINAL.test:443/app";
            const originalNamespace = storageNamespace();
            assert.notEqual(
              originalNamespace,
              hashString("https://original.test/app|/agents/main")
            );
            localStorage.setItem(storageKeyForSessionId(), "session-orig");
            localStorage.setItem(storageKeyForSessionIdSource(), "explicit");
            writeRecentSessions([
              { id: "session-orig", title: "Saved thread", lastUsed: 100 },
            ]);

            state.baseUrl = "";
            state.key = "";
            state.sessionId = null;
            sessionIdIsExplicit = false;

            loadSettings();
            migrateRecentSessions();
            loadRestoredSessionCandidate();
            assert.equal(state.baseUrl, "https://ORIGINAL.test:443/app");
            assert.equal(storageNamespace(), originalNamespace);
            assert.equal(state.sessionId, "session-orig");
            assert.equal(sessionIdIsExplicit, true);
            assert.deepEqual(
              readRecentSessions().map(entry => ({ id: entry.id, title: entry.title })),
              [{ id: "session-orig", title: "Saved thread" }]
            );

            state.sessionId = null;
            sessionIdIsExplicit = false;
            loadSettings();
            location.hash = "#baseUrl=https://original.test/app///";
            assert.equal(loadSettingsFromHash(), true);
            migrateRecentSessions();
            loadRestoredSessionCandidate();
            assert.equal(state.baseUrl, "https://original.test/app");
            assert.equal(
              localStorage.getItem(STORAGE_KEYS.baseUrl),
              "https://original.test/app"
            );
            assert.equal(state.key, "alpha-key");
            assert.equal(state.sessionId, "session-orig");
            assert.equal(sessionIdIsExplicit, true);
            assert.deepEqual(
              readRecentSessions().map(entry => ({ id: entry.id, title: entry.title })),
              [{ id: "session-orig", title: "Saved thread" }]
            );

            showSettings();
            baseUrlInputEl.value = "https://ORIGINAL.test:443/app///";
            baseUrlInputEl.dispatch("input");
            assert.equal(keyInputEl.value, "alpha-key");
            assert.equal(saveSettings(), true);
            assert.equal(state.baseUrl, "https://ORIGINAL.test:443/app");
            assert.equal(state.sessionId, "session-orig");
            assert.equal(sessionIdIsExplicit, true);
            assert.deepEqual(
              readRecentSessions().map(entry => ({ id: entry.id, title: entry.title })),
              [{ id: "session-orig", title: "Saved thread" }]
            );

            showSettings();
            baseUrlInputEl.value = "https://replacement.test";
            baseUrlInputEl.dispatch("input");
            assert.equal(keyInputEl.value, "");
            keyInputEl.value = "beta-key";
            keyInputEl.dispatch("input");
            assert.equal(saveSettings(), true);
            assert.equal(state.baseUrl, "https://replacement.test");
            assert.equal(state.key, "beta-key");
            assert.notEqual(storageNamespace(), originalNamespace);
            assert.equal(state.sessionId, null);
            assert.equal(sessionIdIsExplicit, false);
            assert.deepEqual(readRecentSessions(), []);
            assert.equal(
              localStorage.getItem(`${STORAGE_KEYS.sessionId}.${originalNamespace}`),
              "session-orig"
            );
            """
        )
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_delayed_history_response_cannot_replace_newer_chat_activity() -> None:
    functions = _history_replay_functions(_script_text())
    harness = textwrap.dedent(
        """
        const state = {
          baseUrl: "https://example.test",
          sessionId: "session-a",
        };
        let historyReplayGeneration = 0;
        let historyReplayInFlight = false;
        let restoredGreetingContent = {};
        let resolveFetch;
        let startCalls = 0;
        let stopCalls = 0;
        const rendered = [];
        const statuses = [];
        const chatEl = { innerHTML: "initial" };

        function isValidSessionId(value) { return Boolean(value); }
        function getApiBasePath() { return "/agents/main"; }
        function buildAuthQuery() { return ""; }
        function hideDetails() {}
        function stopWorkflowPolling() { stopCalls += 1; }
        function startWorkflowPolling() { startCalls += 1; }
        function scrollChatToBottom() {}
        function shortSessionId(value) { return value; }
        function setStatus(value) { statuses.push(value); }
        function renderBubble(role, text, meta) {
          rendered.push({ role, text, meta });
          return {};
        }
        globalThis.fetch = () => new Promise((resolve) => { resolveFetch = resolve; });

        __HISTORY_FUNCTIONS__

        const staleReplay = loadSessionHistory("session-a", {
          announce: false,
          replaceView: false,
        });
        chatEl.innerHTML = "new turn";
        invalidateHistoryReplay();
        startWorkflowPolling();
        resolveFetch({
          ok: true,
          json: async () => ({
            messages: [{ role: "user", text: "old message" }],
            truncated: false,
          }),
        });
        await staleReplay;
        if (chatEl.innerHTML !== "new turn" || rendered.length !== 0) {
          throw new Error("stale history replaced newer chat activity");
        }

        chatEl.innerHTML = "before current replay";
        const currentReplay = loadSessionHistory("session-a", {
          announce: true,
          replaceView: false,
        });
        resolveFetch({
          ok: true,
          json: async () => ({
            messages: [{ role: "assistant", text: "latest message" }],
            truncated: true,
          }),
        });
        await currentReplay;
        if (chatEl.innerHTML !== "") {
          throw new Error("current history did not replace the transcript");
        }
        if (rendered.length !== 2 || rendered[0].meta !== "History") {
          throw new Error("truncated replay did not render its history notice");
        }
        if (!statuses.some((value) => value.includes("Older messages were omitted"))) {
          throw new Error("truncated replay did not announce omitted messages");
        }
        if (stopCalls !== 2 || startCalls !== 2 || historyReplayInFlight) {
          throw new Error("history replay did not coordinate workflow polling");
        }
        """
    ).replace("__HISTORY_FUNCTIONS__", functions)

    _run_node(harness)

@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_unavailable_history_shows_notice_only_for_the_current_session() -> None:
    functions = _history_replay_functions(_script_text())
    harness = textwrap.dedent(
        """
        const state = { baseUrl: "https://example.test", sessionId: "session-a" };
        let historyReplayGeneration = 0;
        let historyReplayInFlight = false;
        let restoredGreetingContent = {};
        let status = 501;
        let beforeResponse = () => {};
        const rendered = [];
        const chatEl = { innerHTML: "greeting" };

        function isValidSessionId(value) { return Boolean(value); }
        function getApiBasePath() { return "/agents/main"; }
        function buildAuthQuery() { return ""; }
        function hideDetails() {}
        function stopWorkflowPolling() {}
        function startWorkflowPolling() {}
        function scrollChatToBottom() {}
        function shortSessionId(value) { return value; }
        function setStatus() {}
        function renderBubble(role, text, meta) { rendered.push({ role, text, meta }); return {}; }
        globalThis.fetch = async () => {
          beforeResponse();
          return { ok: false, status, json: async () => ({ error: "unsupported" }) };
        };

        __HISTORY_FUNCTIONS__

        await loadSessionHistory("session-a", { announce: true, replaceView: true });
        if (rendered.length !== 1 || rendered[0].text !== HISTORY_UNAVAILABLE_NOTICE) {
          throw new Error("501 history did not render the notice");
        }
        if (!HISTORY_UNAVAILABLE_NOTICE.includes("not restored") || chatEl.innerHTML !== "") {
          throw new Error("notice wording or transcript reset is wrong");
        }

        rendered.length = 0;
        beforeResponse = () => { state.sessionId = "session-b"; };
        await loadSessionHistory("session-a", { announce: false, replaceView: false });
        if (rendered.length !== 0) {
          throw new Error("notice leaked into a different session");
        }

        beforeResponse = () => {};
        status = 404;
        await loadSessionHistory("session-b", { announce: false, replaceView: false });
        if (rendered.length !== 0) {
          throw new Error("an older server's 404 must stay silent");
        }
        """
    ).replace("__HISTORY_FUNCTIONS__", functions)

    _run_node(harness)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
@pytest.mark.parametrize("history_status", [200, 501])
def test_reload_promotes_server_session_and_loads_history(history_status: int) -> None:
    script = _script_text()
    restore = script[script.index("function loadRestoredSessionCandidate()"):
                     script.index("\n\t\t// Reflect the active session id")]
    promote = script[script.index("function markWorkflowsSupported()"):
                     script.index("\n\t\t// Cheap non-cryptographic hash")]
    probe = script[script.index("async function probeWorkflowsCapability()"):
                   script.index('\n\t\tdocument.addEventListener("visibilitychange"')]
    harness = textwrap.dedent(
        """
        const state = { baseUrl: "https://example.test", sessionId: null };
        let restoredSessionIdCandidate = null;
        let sessionWasFromServer = false;
        let sessionIdIsExplicit = false;
        let workflowsCapability = "unknown";
        let workflowProbeInFlight = false;
        let historyReplayGeneration = 0;
        let historyReplayInFlight = false;
        let restoredGreetingContent = { textContent: "Greeting" };
        const chatEl = { innerHTML: "Greeting" };
        const rendered = [];
        const historyCalls = [];
        let resolveProbe;
        const localStorage = {
          getItem(key) { return key === "session" ? "server-session" : "server"; },
        };

        function storageKeyForSessionId() { return "session"; }
        function storageKeyForSessionIdSource() { return "source"; }
        function isValidSessionId(value) { return Boolean(value); }
        function getApiBasePath() { return "/agents/main"; }
        function buildAuthQuery() { return ""; }
        function hideDetails() {}
        function stopWorkflowPolling() {}
        function startWorkflowPolling() {}
        function persistSessionId() {}
        function updateSessionBar() {}
        function recordSessionActivity() {}
        function markWorkflowsUnsupported() { workflowsCapability = "unsupported"; }
        function scrollChatToBottom() {}
        function shortSessionId(value) { return value; }
        function setStatus() {}
        function renderBubble(role, text, meta) { rendered.push({ role, text, meta }); }
        globalThis.fetch = (url, options) => {
          if (url.endsWith("/workflows")) {
            return new Promise(resolve => { resolveProbe = resolve; });
          }
          historyCalls.push({ url, options });
          return Promise.resolve({
            ok: __HISTORY_STATUS__ === 200,
            status: __HISTORY_STATUS__,
            json: async () => ({ messages: [{ role: "assistant", text: "Earlier reply" }] }),
          });
        };

        __RESTORE__
        __PROMOTE__
        __PROBE__
        __HISTORY__

        loadRestoredSessionCandidate();
        if (state.sessionId !== null || restoredSessionIdCandidate !== "server-session") {
          throw new Error("server-issued ID activated before capability confirmation");
        }
        const pending = probeWorkflowsCapability();
        resolveProbe({ ok: true, status: 200 });
        await pending;
        await new Promise(resolve => setImmediate(resolve));
        if (state.sessionId !== "server-session" || historyCalls.length !== 1
            || historyCalls[0].options.headers["x-ms-session-id"] !== "server-session") {
          throw new Error("promoted server session did not request its history");
        }
        const expected = __HISTORY_STATUS__ === 200 ? "Earlier reply" : HISTORY_UNAVAILABLE_NOTICE;
        if (rendered.length !== 1 || rendered[0].text !== expected) {
          throw new Error("reload did not render transcript or unavailable-history notice");
        }

        // A new server session arriving during the probe must win over the stored ID.
        state.sessionId = null;
        restoredSessionIdCandidate = "server-session";
        workflowsCapability = "unknown";
        const raced = probeWorkflowsCapability();
        state.sessionId = "new-session";
        sessionWasFromServer = true;
        resolveProbe({ ok: true, status: 200 });
        await raced;
        if (state.sessionId !== "new-session" || historyCalls.length !== 1) {
          throw new Error("probe overwrote a newer session or loaded stale history");
        }
        """
    )
    harness = (harness.replace("__HISTORY_STATUS__", str(history_status))
               .replace("__RESTORE__", restore)
               .replace("__PROMOTE__", promote)
               .replace("__PROBE__", probe)
               .replace("__HISTORY__", _history_replay_functions(script)))
    _run_node(harness)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_delayed_workflow_response_is_discarded_after_session_switch() -> None:
    script = _script_text()
    start = script.index("function workflowIdentityIsCurrent(")
    end = script.index("\n\t\tfunction startWorkflowPolling()", start)
    functions = script[start:end]
    harness = textwrap.dedent(
        """
        const state = {
          baseUrl: "https://example.test",
          sessionId: "session-a",
        };
        const document = { visibilityState: "visible" };
        const WORKFLOW_POLL_FAILURE_WARN_AT = 3;
        let workflowEpoch = 0;
        let workflowPollInFlight = false;
        let workflowPollFailureCount = 0;
        let workflowsCapability = "supported";
        let resolveFetch;
        const upserts = [];

        function getApiBasePath() { return "/agents/main"; }
        function buildAuthQuery() { return ""; }
        function markWorkflowsUnsupported() {}
        function upsertWorkflowCard(value) { upserts.push(value); }
        function stopWorkflowPolling() {}
        function resetWorkflowCards() {}
        globalThis.fetch = () => new Promise((resolve) => { resolveFetch = resolve; });

        __WORKFLOW_FUNCTIONS__

        const pending = pollWorkflowsOnce();
        state.sessionId = "session-b";
        resolveFetch({
          ok: true,
          status: 200,
          json: async () => ({ workflows: [{ id: "old-session-workflow" }] }),
        });
        await pending;
        if (upserts.length !== 0) {
          throw new Error("stale workflow response populated the new session");
        }
        if (workflowPollInFlight) {
          throw new Error("workflow poll did not leave single-flight state");
        }
        """
    ).replace("__WORKFLOW_FUNCTIONS__", functions)

    _run_node(harness)


def test_session_changes_invalidate_history_and_workflow_identity() -> None:
    script = _script_text()

    submit_start = script.index('composerEl.addEventListener("submit"')
    submit_end = script.index('promptInputEl.addEventListener("keydown"', submit_start)
    submit_block = script[submit_start:submit_end]
    assert "invalidateHistoryReplay();" in submit_block
    assert "startWorkflowPolling();" in submit_block

    resume_start = script.index(
        "if (sessionIdRaw && !sessionFieldUntouched && sessionIdRaw !== state.sessionId)"
    )
    resume_end = script.index("updateSessionBar();", resume_start)
    resume_block = script[resume_start:resume_end]
    assert "invalidateHistoryReplay();" in resume_block
    assert "resetWorkflowStateForSessionChange();" in resume_block

    new_session_start = script.index('newSessionBtnEl.addEventListener("click"')
    new_session_end = script.index('settingsBtnEl.addEventListener("click"', new_session_start)
    new_session_block = script[new_session_start:new_session_end]
    assert "invalidateHistoryReplay();" in new_session_block
    assert "resetWorkflowStateForSessionChange();" in new_session_block

    poll_start = script.index("async function pollWorkflowsOnce()")
    poll_end = script.index("function startWorkflowPolling()", poll_start)
    poll_block = script[poll_start:poll_end]
    assert "const epoch = workflowEpoch;" in poll_block
    assert poll_block.count("workflowIdentityIsCurrent(") == 3


def _status_formatter_functions(script: str) -> str:
    """Extract the two pure `custom_status` formatter helpers.

    ``formatWorkflowStatus`` and ``formatDynamicWorkflowStatus`` live
    contiguously just above ``renderWorkflowCard`` so they can be lifted
    into a Node harness without their DOM-touching caller.
    """
    start = script.index("function formatWorkflowStatus(")
    end = script.index("function renderWorkflowCard(", start)
    return script[start:end]


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_format_workflow_status_passes_legacy_string_through_verbatim() -> None:
    functions = _status_formatter_functions(_script_text())
    harness = textwrap.dedent(
        """
        __STATUS_FUNCTIONS__

        // Schema version 1: a legacy free-form string must render exactly
        // as authored, byte-for-byte, with no reformatting.
        const legacy = "3/7 tasks done, current=summarize";
        if (formatWorkflowStatus(legacy) !== legacy) {
          throw new Error("legacy string custom_status was not preserved verbatim");
        }
        // Non-string, non-object inputs collapse to an empty status line.
        for (const value of [null, undefined, 42]) {
          if (formatWorkflowStatus(value) !== "") {
            throw new Error("non-string/non-object custom_status did not degrade to empty");
          }
        }
        // An unknown object shape (future schema_version) degrades to JSON,
        // never "[object Object]", and never throws.
        const unknown = { schema_version: 99, foo: "bar" };
        const rendered = formatWorkflowStatus(unknown);
        if (rendered.includes("[object Object]")) {
          throw new Error("unknown object shape stringified to [object Object]");
        }
        if (rendered !== JSON.stringify(unknown)) {
          throw new Error("unknown object shape did not degrade to JSON");
        }
        // A cyclic object can't be JSON-serialized; the formatter must still
        // return a string rather than throwing.
        const cyclic = { schema_version: 5 };
        cyclic.self = cyclic;
        if (typeof formatWorkflowStatus(cyclic) !== "string") {
          throw new Error("unserializable object shape threw instead of degrading");
        }
        """
    ).replace("__STATUS_FUNCTIONS__", functions)

    _run_node(harness)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_format_workflow_status_renders_v2_dynamic_snapshot() -> None:
    functions = _status_formatter_functions(_script_text())
    harness = textwrap.dedent(
        """
        __STATUS_FUNCTIONS__

        // A running for_each expansion: expanded logical node with completed,
        // skipped, and running instances alongside static nodes.
        const running = {
          schema_version: 2,
          counts: {
            logical_total: 3,
            materialized_total: 5,
            completed: 2,
            skipped: 1,
            running: 1,
          },
          nodes: {
            discover: { state: "completed" },
            analyze: {
              state: "running",
              expanded_count: 3,
              instances: {
                "analyze[0]": { state: "completed" },
                "analyze[1]": { state: "skipped" },
                "analyze[2]": { state: "running" },
              },
            },
            summarize: { state: "pending" },
          },
        };
        const runningLine = formatWorkflowStatus(running);
        const expectedRunning =
          "2/5 done \u00b7 1 running \u00b7 1 skipped — " +
          "discover: completed, analyze: running (1/3), summarize: pending";
        if (runningLine !== expectedRunning) {
          throw new Error("running v2 snapshot rendered as: " + runningLine);
        }

        // An aggregated for_each node after its ordered result committed.
        const aggregated = {
          schema_version: 2,
          counts: {
            logical_total: 2,
            materialized_total: 2,
            completed: 1,
            skipped: 1,
            running: 0,
          },
          nodes: {
            analyze: {
              state: "aggregated",
              expanded_count: 2,
              instances: {
                "analyze[0]": { state: "completed" },
                "analyze[1]": { state: "skipped" },
              },
            },
            summarize: { state: "completed" },
          },
        };
        const aggregatedLine = formatWorkflowStatus(aggregated);
        if (aggregatedLine !==
          "1/2 done \u00b7 1 skipped — analyze: aggregated (1/2), summarize: completed") {
          throw new Error("aggregated v2 snapshot rendered as: " + aggregatedLine);
        }

        // A freshly-expanded node (materialized, nothing running yet) must
        // surface the `expanded` state and a 0/N instance progress.
        const expanded = {
          schema_version: 2,
          counts: {
            logical_total: 2,
            materialized_total: 3,
            completed: 0,
            skipped: 0,
            running: 0,
          },
          nodes: {
            analyze: {
              state: "expanded",
              expanded_count: 2,
              instances: {
                "analyze[0]": { state: "pending" },
                "analyze[1]": { state: "pending" },
              },
            },
          },
        };
        const expandedLine = formatWorkflowStatus(expanded);
        if (!expandedLine.includes("analyze: expanded (0/2)")) {
          throw new Error("expanded v2 snapshot missing instance progress: " + expandedLine);
        }
        if (!expandedLine.startsWith("0/3 done")) {
          throw new Error("expanded v2 snapshot miscounted: " + expandedLine);
        }

        // Malformed / partial v2 objects must degrade, not throw.
        for (const partial of [
          { schema_version: 2 },
          { schema_version: 2, counts: null, nodes: "oops" },
          { schema_version: 2, counts: {}, nodes: { a: null } },
        ]) {
          const out = formatWorkflowStatus(partial);
          if (typeof out !== "string") {
            throw new Error("partial v2 snapshot did not degrade to a string");
          }
          if (out.includes("[object Object]")) {
            throw new Error("partial v2 snapshot leaked [object Object]");
          }
        }
        """
    ).replace("__STATUS_FUNCTIONS__", functions)

    _run_node(harness)
