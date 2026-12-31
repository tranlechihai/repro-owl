using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;

namespace ReproOwl
{
    /// <summary>
    /// The Player's end of protocol v1. Starts only when the runner launched this Player: --reproowl-url, --reproowl-run,
    /// --reproowl-evidence on the command line and the session token in REPROOWL_TOKEN. Otherwise it does nothing at all.
    /// </summary>
    public sealed class OwlAgent : MonoBehaviour
    {
        public const int Protocol = 1;
        private const float Beat = 2f, Silence = 6f, GiveUp = 20f;

        private GameAdapter game;
        private OwlLink link;
        private OwlInput input;
        private OwlObserver observer;
        private OwlCapture capture;
        private string run, build, token, session, fault;
        private int seq;
        private float beatAt, heardAt, stateAt, perfAt;
        private bool greeted;
        private Coroutine acting;
        private string actingId;
        private readonly Dictionary<string, List<Dictionary<string, object>>> answered = new Dictionary<string, List<Dictionary<string, object>>>();
        private OwlPerf costs;
        private int logs;
        private OwlWitness witness;
        private OwlMoves moves;
        private OwlGhost ghost;
        private OwlMotion motion;
        private float fellAt;
        private static bool frozen;
        private static float scaleWas = 1f;
        private static bool soundWas;

        /// <summary>The game's own time scale, also while ReproOwl holds time still. Adapters should read this instead of Time.timeScale.</summary>
        public static float GameScale => frozen ? scaleWas : Time.timeScale;

        private static string Arg(string name) => OwlArgs.Get(name);

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        private static void Launch()
        {
            string url = Arg("--reproowl-url");
            if (string.IsNullOrEmpty(url)) return;
            if (GameAdapter.Current == null) GameAdapter.Current = new UniversalAdapter(Arg("--reproowl-project") ?? "", Arg("--reproowl-watch"));
            var go = new GameObject("ReproOwl");
            DontDestroyOnLoad(go);
            go.AddComponent<OwlAgent>().Connect(url);
        }

        private void Connect(string url)
        {
            game = GameAdapter.Current;
            run = Arg("--reproowl-run") ?? "";
            build = Arg("--reproowl-build") ?? "";
            fault = Arg("--reproowl-fault") ?? "";
            token = Application.isEditor ? Arg("--reproowl-token") ?? "" : Environment.GetEnvironmentVariable("REPROOWL_TOKEN") ?? "";
            string evidence = Arg("--reproowl-evidence");
            Application.runInBackground = true;
            QualitySettings.vSyncCount = 0;
            input = new OwlInput();
            observer = new OwlObserver(game);
            witness = new OwlWitness(input, observer, Event);
            moves = new OwlMoves(input, game);
            if (!(game is UniversalAdapter)) moves.Given();
            if (fault.Length > 0 && !game.EnableFault(fault)) Debug.LogError("ReproOwl: unknown fault " + fault);
            if (!string.IsNullOrEmpty(evidence) && Directory.Exists(evidence))
            {
                capture = gameObject.AddComponent<OwlCapture>();
                capture.folder = evidence;
                capture.watch = Arg("--reproowl-frame-watch") == "1";
                capture.report = (name, data) => Event(name, data);
                if (capture.watch)
                {
                    motion = gameObject.AddComponent<OwlMotion>();
                    motion.view = () => game.View;
                    motion.paused = () => frozen || session == null;
                    motion.report = (name, data) => Event(name, data);
                    motion.strip = (why, ago) => capture.Strip(why, ago);
                }
                ghost = gameObject.AddComponent<OwlGhost>();
                ghost.folder = evidence;
                ghost.report = (name, data) => Event(name, data);
                ghost.excuse = seconds => costs?.Excuse(seconds);
            }
            Application.logMessageReceived += OnLog;
            heardAt = Time.realtimeSinceStartup;
            costs = new OwlPerf();
            link = new OwlLink(new Uri(url));
        }

        // ------------------------------------------------------------------ sending

        private Dictionary<string, object> Send(string type, Dictionary<string, object> body)
        {
            var message = new Dictionary<string, object> { ["v"] = Protocol, ["run"] = run, ["seq"] = ++seq, ["type"] = type };
            if (session != null) message["session"] = session;
            foreach (var pair in body) message[pair.Key] = pair.Value;
            link.Send(Json.Write(message));
            return body;
        }

        private static long Now => (long)(Time.realtimeSinceStartupAsDouble * 1000);

        private void Event(string name, Dictionary<string, object> data)
        {
            if (session == null) return;
            Send("event", new Dictionary<string, object> { ["name"] = name, ["data"] = data, ["frame_id"] = Time.frameCount, ["mono_ms"] = Now, ["action_id"] = actingId });
        }

        private void OnLog(string message, string stack, LogType type)
        {
            if (session == null || type == LogType.Log || type == LogType.Warning || ++logs > 200) return;
            string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            string Clean(string s) => (home.Length > 1 ? s.Replace(home, "~") : s).Substring(0, Math.Min(1500, (home.Length > 1 ? s.Replace(home, "~") : s).Length));
            Send("log", new Dictionary<string, object> { ["level"] = type.ToString().ToLowerInvariant(), ["message"] = Clean(message), ["stack"] = Clean(stack ?? ""), ["strip"] = type == LogType.Exception && capture != null && logs <= 12 ? capture.Strip("error") : null, ["frame_id"] = Time.frameCount, ["mono_ms"] = Now });
        }

        private void SendState()
        {
            stateAt = Time.realtimeSinceStartup;
            Send("state", new Dictionary<string, object> { ["state_rev"] = observer.Revision, ["frame_id"] = Time.frameCount, ["mono_ms"] = Now, ["state"] = observer.Last });
        }

        private void SendPerf()
        {
            perfAt = Time.realtimeSinceStartup + 5f;
            Dictionary<string, object> body = costs.Take();
            if (body == null) return;
            body["mono_ms"] = Now;
            if (capture != null)
                body["capture"] = new Dictionary<string, object>
                { ["rendered"] = capture.Rendered, ["requested"] = capture.Requested, ["received"] = capture.Received, ["skipped"] = capture.Skipped, ["failed"] = capture.Failed };
            Send("perf", body);
        }

        // ------------------------------------------------------------------ the loop

        private void Update()
        {
            if (link == null) return;
            game.Tick();
            if (frozen)
            {
                if (Time.timeScale != 0f) { scaleWas = Time.timeScale; Time.timeScale = 0f; }   // the game set it meanwhile: that is what it gets back
            }
            else costs.Tick();
            if (input.Given) witness.Tick();
            Fallen();
            float now = Time.realtimeSinceStartup;
            if (link.Open && !greeted)
            {
                greeted = true;
                var can = new List<object> { "observe", "input" };
                if (capture != null) can.Add("capture");
                can.Add("audit");
                can.Add("world");
                if (motion != null) can.Add("motion");
                if (ghost != null) can.Add("ghost");
                if (OwlHooks.Device != null) can.Add("devices");
                if (Application.isEditor) can.Add("slots");   // each kind of test keeps its own save (OwlSaves)
                can.AddRange(new[] { "freeze", "double", "interrupt", "hands" });
                foreach (string c in game.Capabilities) can.Add(c);
                Send("hello", new Dictionary<string, object>
                {
                    ["token"] = token, ["project"] = game.Project, ["build"] = build, ["unity"] = Application.unityVersion, ["platform"] = Application.platform.ToString(),
                    ["capabilities"] = can, ["viewport"] = new[] { Screen.width, Screen.height }, ["fault"] = fault, ["game_version"] = Application.version,
                });
            }
            while (link.Inbox.TryDequeue(out var message)) { heardAt = now; Take(message); }
            if (session != null)
            {
                if (now >= beatAt) { beatAt = now + Beat; Send("heartbeat", new Dictionary<string, object> { ["mono_ms"] = Now, ["frame_id"] = Time.frameCount }); }
                if (now >= perfAt) SendPerf();
                if (Time.frameCount % 6 == 0 && Look() || now - stateAt > 1f) SendState();
            }
            // Nobody is steering: let go of everything, then leave instead of lying around on the desktop.
            if (now - heardAt > Silence || link.Lost) { StopActing("aborted", "runner_silent"); Thaw(); }
            if (now - heardAt > GiveUp || link.Lost && now - heardAt > 3f) Quit();
        }

        /// <summary>While time stands still the last look stays true; a paused clock is our doing, not the game's.</summary>
        private bool Look() => !(frozen && observer.Last != null) && observer.Refresh();

        private void Freeze()
        {
            if (frozen) return;
            scaleWas = Time.timeScale;
            soundWas = AudioListener.pause;
            frozen = true;
            Time.timeScale = 0f;
            AudioListener.pause = true;
        }

        private void Thaw()
        {
            if (!frozen) return;
            frozen = false;
            Time.timeScale = scaleWas;
            AudioListener.pause = soundWas;
            costs?.Excuse(0.3f);
        }

        private void Quit()
        {
            Thaw();
            link.Dispose();
            link = null;
            if (OwlHooks.Leave != null) OwlHooks.Leave();
            else Application.Quit(0);
        }

        private void Take(Dictionary<string, object> m)
        {
            if (!(m.TryGetValue("v", out object v) && v is double version && (int)version == Protocol) || Str(m, "run") != run) return;
            string type = Str(m, "type");
            if (type == "ready" && session == null) { session = Str(m, "session"); observer.Refresh(); SendState(); return; }
            if (session == null || Str(m, "session") != session) return;
            switch (type)
            {
                case "observe": Look(); SendState(); break;
                case "act": Act(m); break;
                case "stop": StopActing("aborted", "stop"); Thaw(); input.ReleaseAll(); if (m.TryGetValue("quit", out object q) && q is true) Quit(); break;
            }
        }

        private static string Str(Dictionary<string, object> m, string key) => m.TryGetValue(key, out object v) ? v as string ?? "" : "";
        private static float Num(Dictionary<string, object> m, string key, float otherwise) => m.TryGetValue(key, out object v) && v is double d ? (float)d : otherwise;
        private static bool Xy(Dictionary<string, object> m, string key, out Vector2 at)
        {
            at = default;
            if (!m.TryGetValue(key, out object v) || !(v is List<object> l) || l.Count != 2 || !(l[0] is double x) || !(l[1] is double y) || x < 0 || x > 1 || y < 0 || y > 1) return false;
            at = OwlInput.ToScreen(new Vector2((float)x, (float)y));
            return true;
        }

        // ------------------------------------------------------------------ actions

        private void Answer(string type, string id, Dictionary<string, object> body)
        {
            body["id"] = id;
            Send(type, body);
            if (!answered.TryGetValue(id, out var list)) answered[id] = list = new List<Dictionary<string, object>>();
            body["_type"] = type;
            list.Add(body);
        }

        private void Act(Dictionary<string, object> m)
        {
            string id = Str(m, "id"), op = Str(m, "op");
            if (id.Length == 0) return;
            // Asked again after a lost answer: say the same thing, never do it twice.
            if (answered.TryGetValue(id, out var before))
            {
                foreach (var b in before) { var copy = new Dictionary<string, object>(b); string type = (string)copy["_type"]; copy.Remove("_type"); Send(type, copy); }
                return;
            }
            string refuse = null;
            if (op != "freeze" && op != "capture" && op != "audit" && op != "world" && op != "scan") Thaw();   // a move needs a running game
            Look();
            IEnumerator work = null;
            if (acting != null) refuse = "busy";
            else if (input.Given && (op == "tap" || op == "hold" || op == "drag" || op == "key" || op == "double" || op == "look_at" || op == "walk_to" || op == "learn" || op == "roam")) refuse = "person_plays";
            else if (m.TryGetValue("state_rev", out object rev) && rev is double known && (int)known != observer.Revision) refuse = "stale_state";
            else if ((work = Work(op, m, ref refuse)) == null && refuse == null) refuse = "unknown_op";
            var ack = new Dictionary<string, object> { ["accepted"] = refuse == null, ["state_rev"] = observer.Revision };
            if (refuse != null) ack["reason"] = refuse;
            Answer("ack", id, ack);
            if (refuse != null) { SendState(); return; }
            actingId = id;
            acting = StartCoroutine(Run(id, work, Num(m, "timeout_ms", 5000f) / 1000f));
        }

        private IEnumerator Work(string op, Dictionary<string, object> m, ref string refuse)
        {
            switch (op)
            {
                case "tap": case "hold":
                    if (!Xy(m, "xy", out Vector2 at)) { refuse = "bad_xy"; return null; }
                    return Tap(at, op == "tap" ? 0.08f : Num(m, "ms", 800f) / 1000f);
                case "double":
                    if (!Xy(m, "xy", out Vector2 spot)) { refuse = "bad_xy"; return null; }
                    return Twice(spot);
                case "freeze":
                    return Hold(!(m.TryGetValue("on", out object on) && on is false));
                case "interrupt":
                    costs.Excuse(Num(m, "ms", 2000f) / 1000f + 0.5f);
                    return Interrupt(Num(m, "ms", 2000f) / 1000f);
                case "hands":
                    if (Str(m, "who") == "person") input.Give(); else input.TakeBack();
                    return Hold(false);
                case "drag":
                    if (!Xy(m, "xy", out Vector2 from) || !Xy(m, "to", out Vector2 to)) { refuse = "bad_xy"; return null; }
                    return Drag(from, to, Num(m, "ms", 400f) / 1000f);
                case "key":
                    if (!Enum.TryParse(Str(m, "key"), true, out Key key) || key == Key.None) { refuse = "bad_key"; return null; }
                    return HoldKey(key, Num(m, "ms", 80f) / 1000f);
                case "look_at": case "walk_to":
                    if (game.Body == null || game.View == null) { refuse = "no_body"; return null; }
                    if (moves.Known && (op == "look_at" ? moves.Look : moves.Walk) == OwlMoves.None) { refuse = "cannot_steer"; return null; }
                    Func<Vector3?> where = Where(m);
                    if (where == null || where() == null) { refuse = "unknown_target"; return null; }
                    return op == "look_at" ? LookAt(where) : WalkTo(where, Num(m, "distance", 1.5f));
                case "learn":
                    if (game.Body == null || game.View == null) { refuse = "no_body"; return null; }
                    return Learn();
                case "scan":
                    if (ghost == null) { refuse = "no_capture"; return null; }
                    if (m.TryGetValue("on", out object go) && go is false) { ghost.Stop(); return Hold(frozen); }
                    if (game.Body == null || game.View == null) { refuse = "no_body"; return null; }
                    return Scan((int)Num(m, "spots", 40f), m.ContainsKey("point") ? Where(m)?.Invoke() : null);
                case "roam":
                    if (ghost == null || ghost.Map == null || game.Body == null || ghost.Body != game.Body) { refuse = "no_map"; return null; }
                    if (moves.Walk == OwlMoves.None) { refuse = "cannot_steer"; return null; }
                    return Roam(Num(m, "ms", 6000f) / 1000f);
                case "capture":
                    if (capture == null) { refuse = "no_capture"; return null; }
                    string name = Str(m, "name");
                    if (!System.Text.RegularExpressions.Regex.IsMatch(name, "^[a-z0-9_-]{1,64}$")) { refuse = "bad_name"; return null; }
                    costs.Excuse(0.4f);
                    return Shoot(name);
                case "audit":
                    costs.Excuse(0.3f);
                    return Audit();
                case "world":
                    costs.Excuse(0.3f);
                    return World();
                case "device":
                    if (OwlHooks.Device == null) { refuse = "no_devices"; return null; }
                    costs.Excuse(1.5f);
                    return Swap(Str(m, "device"));
            }
            return null;
        }

        private Func<Vector3?> Where(Dictionary<string, object> m)
        {
            if (m.TryGetValue("point", out object p) && p is List<object> l && l.Count == 3 && l[0] is double x && l[1] is double y && l[2] is double z)
                return () => new Vector3((float)x, (float)y, (float)z);
            if (Xy(m, "xy", out Vector2 seen))   // a place in the picture: what is there in the world
            {
                Ray ray = game.View.ScreenPointToRay(seen);
                foreach (RaycastHit h in Physics.RaycastAll(ray, 80f, ~0, QueryTriggerInteraction.Ignore).OrderBy(h => h.distance))
                    if (!h.collider.transform.IsChildOf(game.Body)) { Vector3 spot = h.point; return () => spot; }
                return null;
            }
            string id = Str(m, "object");
            return id.Length == 0 ? (Func<Vector3?>)null : () => observer.Target(id)?.point;
        }

        private string status, hit, note;
        private Dictionary<string, object> data;

        /// <summary>One action at a time, always ending in a released mouse and keyboard and exactly one result.</summary>
        private IEnumerator Run(string id, IEnumerator work, float limit)
        {
            status = "handled";
            hit = note = null;
            data = null;
            float until = Time.realtimeSinceStartup + limit;
            while (true)
            {
                bool more;
                try { more = work.MoveNext(); }
                catch (Exception e) { status = "error"; note = e.GetType().Name + ": " + e.Message; break; }
                if (!more) break;
                if (Time.realtimeSinceStartup > until) { status = "timeout"; break; }
                yield return work.Current;
            }
            Finish(id);
        }

        private void Finish(string id)
        {
            acting = null;
            moves.Rest();
            input.ReleaseAll();
            Look();
            var body = new Dictionary<string, object> { ["status"] = status, ["hit"] = hit, ["frame_id"] = Time.frameCount, ["mono_ms"] = Now, ["state_rev"] = observer.Revision };
            if (note != null) body["note"] = note;
            if (data != null) body["data"] = data;
            Answer("result", id, body);
            SendState();
            actingId = null;
        }

        private void StopActing(string how, string why)
        {
            if (acting == null) return;
            StopCoroutine(acting);
            status = how;
            note = why;
            Finish(actingId);
        }

        private IEnumerator Tap(Vector2 at, float seconds)
        {
            input.MoveTo(at);
            yield return null;
            yield return null;
            hit = observer.Hit(at);
            input.Left(true);
            for (float t = 0; t < seconds; t += Time.unscaledDeltaTime) yield return null;
            input.Left(false);
            yield return null;
            yield return null;
            if (hit == null) status = "no_effect";
        }

        /// <summary>Two presses as fast as a thumb can: what the game knows between them shows whether the second one counted again.</summary>
        private IEnumerator Twice(Vector2 at)
        {
            input.MoveTo(at);
            yield return null;
            yield return null;
            hit = observer.Hit(at);
            for (int n = 0; n < 2; n++)
            {
                input.Left(true);
                yield return null;
                yield return null;
                input.Left(false);
                yield return null;
                yield return null;
                if (n > 0) break;
                observer.Refresh();
                data = new Dictionary<string, object> { ["between"] = observer.Last["facts"] };
            }
            if (hit == null) status = "no_effect";
        }

        private IEnumerator Hold(bool on)
        {
            if (on) Freeze(); else Thaw();
            yield break;
        }

        /// <summary>A call comes in, then the player is back. The game is told what a phone would tell it, and time stands still in between.</summary>
        private IEnumerator Interrupt(float seconds)
        {
            Tell("OnApplicationFocus", false);
            Tell("OnApplicationPause", true);
            Freeze();
            for (float t = 0; t < seconds; t += Time.unscaledDeltaTime) yield return null;
            Thaw();
            Tell("OnApplicationPause", false);
            Tell("OnApplicationFocus", true);
            yield return null;
            yield return null;
        }

        private static void Tell(string message, bool value)
        {
            foreach (MonoBehaviour b in FindObjectsByType<MonoBehaviour>(FindObjectsInactive.Exclude, FindObjectsSortMode.InstanceID))
            {
                if (b == null || b.GetType().Namespace == nameof(ReproOwl)) continue;
                System.Reflection.MethodInfo method = null;
                for (Type t = b.GetType(); t != null && t != typeof(MonoBehaviour) && method == null; t = t.BaseType)
                    method = t.GetMethod(message, System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.DeclaredOnly);
                if (method == null) continue;
                try { if (method.Invoke(b, method.GetParameters().Length == 1 ? new object[] { value } : null) is IEnumerator more && b.isActiveAndEnabled) b.StartCoroutine(more); }
                catch (System.Reflection.TargetInvocationException e) { Debug.LogException(e.InnerException, b); }   // as Unity itself would report it
            }
        }

        private IEnumerator Drag(Vector2 from, Vector2 to, float seconds)
        {
            input.MoveTo(from);
            yield return null;
            yield return null;
            hit = observer.Hit(from);
            input.Left(true);
            yield return null;
            for (float t = 0; t < seconds; t += Time.unscaledDeltaTime) { input.MoveTo(Vector2.Lerp(from, to, t / seconds)); yield return null; }
            input.MoveTo(to);
            yield return null;
            input.Left(false);
            yield return null;
            yield return null;
        }

        private IEnumerator HoldKey(Key key, float seconds)
        {
            Camera view = game.View;
            hit = view != null ? observer.Hit(new Vector2(Screen.width * 0.5f, Screen.height * 0.5f)) : null;
            input.Press(key, true);
            yield return null;
            for (float t = 0; t < seconds; t += Time.unscaledDeltaTime) yield return null;
            input.Press(key, false);
            yield return null;
            yield return null;
        }

        /// <summary>Degrees the view still has to turn: x right, y up.</summary>
        private Vector2 Off(Vector3 point)
        {
            Transform view = game.View.transform;
            Vector3 to = point - view.position;
            float yaw = Mathf.Atan2(to.x, to.z) * Mathf.Rad2Deg, pitch = Mathf.Atan2(to.y, new Vector2(to.x, to.z).magnitude) * Mathf.Rad2Deg;
            return new Vector2(Mathf.DeltaAngle(view.eulerAngles.y, yaw), pitch - Mathf.DeltaAngle(0, -view.eulerAngles.x));
        }

        private void Turn(Vector2 off)
        {
            // Part of the way each frame, as a hand would; full steps overshoot when a frame is late.
            float per = Mathf.Abs(moves.Degrees) < 0.001f ? 0.13f : moves.Degrees;
            moves.Swivel(Vector2.ClampMagnitude(new Vector2(off.x / per, off.y / Mathf.Abs(per)) * 0.35f, 90f));
        }

        private IEnumerator LookAt(Func<Vector3?> where)
        {
            moves.Turn(true);
            yield return null;
            yield return null;
            for (int steady = 0; steady < 3;)
            {
                Vector3? point = where();
                if (point == null) { status = "no_effect"; note = "target_gone"; break; }
                Vector2 off = Off(point.Value);
                if (off.magnitude < 0.8f) steady++;
                else { steady = 0; Turn(off); }
                yield return null;
            }
            moves.Turn(false);
            yield return null;
            yield return null;
            hit = observer.Hit(new Vector2(Screen.width * 0.5f, Screen.height * 0.5f));
        }

        /// <summary>Round the corners where the place has been measured, straight ahead where not.</summary>
        private IEnumerator WalkTo(Func<Vector3?> where, float distance)
        {
            Vector3? goal = where();
            if (goal == null) { status = "no_effect"; note = "target_gone"; yield break; }
            List<Vector3> way = ghost != null && ghost.Map != null && ghost.Body == game.Body ? ghost.Map.Way(game.Body.position, null, goal) : null;
            if (way != null && (way.Count == 0 || OwlObserver.Flat(goal.Value - way[way.Count - 1]).magnitude > distance + 0.6f))   // shut when the map was drawn, open now?
            {
                var again = ghost.Again();
                while (again.MoveNext()) yield return again.Current;
                if (game.Body == null || (goal = where()) == null) { status = "no_effect"; note = "target_gone"; yield break; }
                if (ghost.Map != null) way = ghost.Map.Way(game.Body.position, null, goal);
            }
            var walk = Follow(way ?? new List<Vector3>(), where, distance, float.MaxValue);
            while (walk.MoveNext()) yield return walk.Current;
            if (status != "handled" || moves.Look == OwlMoves.None) yield break;
            // There: face it, so that what the game offers for it comes up.
            var look = LookAt(where);
            float until = Time.realtimeSinceStartup + 1.5f;
            while (Time.realtimeSinceStartup < until && look.MoveNext()) yield return look.Current;
            moves.Rest();
        }

        /// <summary>Walks the way, then on to the goal itself as long as there is one.</summary>
        private IEnumerator Follow(List<Vector3> way, Func<Vector3?> where, float distance, float seconds)
        {
            Transform body = game.Body;
            float end = Time.realtimeSinceStartup + seconds, markAt = Time.realtimeSinceStartup;
            Vector3 mark = body.position;
            int next = 0;
            bool turn = moves.Both && moves.Look != OwlMoves.None;
            moves.Turn(turn);
            yield return null;
            while (Time.realtimeSinceStartup < end)
            {
                if (body == null || game.View == null) { status = "no_effect"; note = "body_gone"; break; }
                Vector3? goal = where?.Invoke();
                if (where != null && goal == null) { status = "no_effect"; note = "target_gone"; break; }
                if (goal != null && OwlObserver.Flat(goal.Value - body.position).magnitude <= distance) break;
                while (next < way.Count && OwlObserver.Flat(way[next] - body.position).magnitude < 0.4f) next++;
                if (next >= way.Count && goal == null) break;
                if (next >= way.Count && way.Count > 0 && goal != null && OwlObserver.Flat(goal.Value - way[way.Count - 1]).magnitude > distance + 0.6f) { note = "as_near_as_it_gets"; break; }
                Vector3 to = OwlObserver.Flat((next < way.Count ? way[next] : goal.Value) - body.position);
                float off = Mathf.DeltaAngle(game.View.transform.eulerAngles.y, Mathf.Atan2(to.x, to.z) * Mathf.Rad2Deg);
                if (turn)
                {
                    float pitch = game.View.transform.IsChildOf(body) ? Mathf.DeltaAngle(0, game.View.transform.eulerAngles.x) : 0f;
                    Turn(new Vector2(off, pitch));   // eyes level while walking
                }
                // The feet go where they should even while the head is still turning.
                moves.Push(turn && Mathf.Abs(off) < 20f ? Vector2.up : new Vector2(Mathf.Sin(off * Mathf.Deg2Rad), Mathf.Cos(off * Mathf.Deg2Rad)));
                if (OwlObserver.Flat(body.position - mark).magnitude > 0.2f) { mark = body.position; markAt = Time.realtimeSinceStartup; }
                else if (Time.realtimeSinceStartup - markAt > 2f)
                {
                    status = "no_effect";
                    note = "stuck";
                    if (ghost != null && ghost.Map != null && next < way.Count) ghost.Map.Shut(body.position + to.normalized * 0.5f);
                    break;
                }
                yield return null;
            }
            moves.Rest();
            yield return null;
            yield return null;
        }

        private IEnumerator Learn()
        {
            costs.Excuse(0.1f);
            if (!(game is UniversalAdapter)) moves.Given();
            else { var learn = moves.Learn(); while (learn.MoveNext()) yield return learn.Current; }
            data = new Dictionary<string, object> { ["walk"] = moves.Walk, ["look"] = moves.Look, ["degrees"] = moves.Degrees, ["speed"] = moves.Speed, ["kept"] = moves.Kept };
            if (moves.Walk == OwlMoves.None || moves.Kept) status = "no_effect";
        }

        private IEnumerator Scan(int spots, Vector3? only)
        {
            bool done = false;
            StartCoroutine(ghost.Begin(game.Body, game.View, spots, only, d => { data = d; done = true; }));
            while (!done) yield return null;
            if (data == null) { status = "no_effect"; note = "nowhere_to_walk"; }
        }

        /// <summary>On to where the player has not been, nearest first.</summary>
        private IEnumerator Roam(float seconds)
        {
            float end = Time.realtimeSinceStartup + seconds;
            int stuck = 0;
            var again = ghost.Again(15f);
            while (again.MoveNext()) yield return again.Current;
            if (game.Body == null || ghost.Map == null) { status = "no_effect"; note = "body_gone"; yield break; }
            Vector3 from = game.Body.position;
            while (Time.realtimeSinceStartup < end && stuck < 3)
            {
                OwlMap map = ghost.Map;
                Vector3 here = game.Body.position;
                List<Vector3> way = map.Way(here, c => !c.walked && !c.door && (c.at - here).sqrMagnitude > 4f) ?? map.Way(here, c => !c.walked && !c.door);
                if (way == null || way.Count == 0) { note = "all_walked"; break; }
                var walk = Follow(way, null, 0.4f, end - Time.realtimeSinceStartup);
                while (walk.MoveNext()) yield return walk.Current;
                if (game.Body == null || ghost.Map != map) { note = "body_gone"; break; }
                if (status == "no_effect") { stuck++; status = "handled"; }
            }
            if (ghost.Map == null) yield break;
            var (all, walked, behind) = ghost.Map.Count();
            data = new Dictionary<string, object> { ["cells"] = all, ["walked"] = walked, ["behind_doors"] = behind, ["stuck"] = stuck, ["map"] = ghost.Map.Picture() };
            if (stuck >= 3 && OwlObserver.Flat(game.Body.position - from).magnitude < 0.5f) { status = "no_effect"; note = "stuck"; }
        }

        /// <summary>Through the floor: far below everything that can be walked on.</summary>
        private void Fallen()
        {
            if (ghost == null || ghost.Map == null || game.Body == null || Time.realtimeSinceStartup < fellAt) return;
            fellAt = Time.realtimeSinceStartup + 1f;
            float low = float.MaxValue;
            foreach (OwlMap.Cell c in ghost.Map.cells) low = Mathf.Min(low, c.at.y);
            Vector3 p = game.Body.position;
            if (p.y > low - 12f) return;
            fellAt = Time.realtimeSinceStartup + 30f;
            Event("fell", new Dictionary<string, object> { ["at"] = new[] { p.x, p.y, p.z }, ["floor"] = low });
        }

        /// <summary>Asked twice, half a second apart: what is falling, swinging or being carried is not where it was.</summary>
        private IEnumerator World()
        {
            var first = new HashSet<string>();
            foreach (object f in (List<object>)OwlWorld.Check(game.View, game.Body)["findings"]) { var d = (Dictionary<string, object>)f; first.Add(d["kind"] + "|" + d["object"] + "|" + d["what"]); }
            yield return new WaitForSecondsRealtime(0.5f);
            data = OwlWorld.Check(game.View, game.Body);
            ((List<object>)data["findings"]).RemoveAll(f => { var d = (Dictionary<string, object>)f; return !first.Contains(d["kind"] + "|" + d["object"] + "|" + d["what"]); });
        }

        private IEnumerator Audit()
        {
            Dictionary<string, float[]> first = OwlLayout.Places(), places = new Dictionary<string, float[]>();
            yield return new WaitForSecondsRealtime(0.2f);
            yield return new WaitForEndOfFrame();
            foreach (var pair in OwlLayout.Places())   // what is on the move has no place to compare
                if (first.TryGetValue(pair.Key, out float[] was) && Mathf.Abs(was[0] - pair.Value[0]) + Mathf.Abs(was[1] - pair.Value[1]) + Mathf.Abs(was[2] - pair.Value[2]) + Mathf.Abs(was[3] - pair.Value[3]) < 0.004f) places[pair.Key] = pair.Value;
            data = new Dictionary<string, object>
            {
                ["places"] = places,
                ["findings"] = OwlLayout.Check(), ["viewport"] = new[] { Screen.width, Screen.height }, ["dpi"] = Screen.dpi,
                ["safe"] = new[] { Screen.safeArea.xMin / Screen.width, 1f - Screen.safeArea.yMax / Screen.height, Screen.safeArea.width / Screen.width, Screen.safeArea.height / Screen.height },
            };
        }

        /// <summary>Another phone, then a moment for the layout to follow.</summary>
        private IEnumerator Swap(string name)
        {
            data = OwlHooks.Device(name);
            if (data == null) { status = "no_effect"; note = "unknown_device"; yield break; }
            for (int i = 0; i < 6; i++) yield return null;
            yield return new WaitForSecondsRealtime(0.12f);
            Canvas.ForceUpdateCanvases();
            yield return null;
        }

        private IEnumerator Shoot(string name)
        {
            string file = null;
            bool done = false;
            capture.Shot(name, f => { file = f; done = true; });
            while (!done) yield return null;
            if (file == null) { status = "error"; note = "capture_failed"; }
            else hit = "file:" + file;
        }

        private void OnApplicationQuit()
        {
            Thaw();
            Application.logMessageReceived -= OnLog;
            input?.Dispose();
            costs?.Dispose();
            link?.Dispose();
        }
    }
}
