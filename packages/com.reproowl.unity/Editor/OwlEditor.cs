using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using UnityEditor;
using UnityEditor.Compilation;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace ReproOwl.Editor
{
    /// <summary>
    /// The Editor's end of the line to the local ReproOwl service. Plays the game when asked, and leaves the Editor as it found it:
    /// saves, quality settings, run-in-background, start scene and simulated phone all go back. Never touches a Play session of the developer's.
    /// </summary>
    [InitializeOnLoad]
    public static class OwlEditor
    {
        public const string DefaultUrl = "http://127.0.0.1:47800";
        private const string Before = "ReproOwl.Before", Errors = "ReproOwl.CompileErrors", Mine = "ReproOwl.Mine", Began = "ReproOwl.Began";
        private static OwlLink link;
        private static double retryAt, beatAt;
        private static bool greeted;
        private static string told = "";
        private static readonly MethodInfo tick = typeof(EditorApplication).GetMethod("SignalTick", BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public);
        private static System.Threading.Timer heart;
        private static IEnumerator work;
        private static string workId;

        public static bool Connected => link != null && link.Open && greeted;
        public static string Url => EditorPrefs.GetString("ReproOwl.Url", DefaultUrl);
        /// <summary>The service's name for this project, once it has answered.</summary>
        public static string Project { get => SessionState.GetString("ReproOwl.Project", ""); private set => SessionState.SetString("ReproOwl.Project", value); }
        /// <summary>This Play session was started by ReproOwl.</summary>
        public static bool Playing => SessionState.GetBool(Mine, false);
        public static event Action Changed;

        static OwlEditor()
        {
            // Asset import workers and batch builds load this too, and are nobody's Editor.
            if (AssetDatabase.IsAssetImportWorkerProcess() || Application.isBatchMode) return;
            EditorApplication.update += Update;
            EditorApplication.playModeStateChanged += PlayMode;
            AssemblyReloadEvents.beforeAssemblyReload += Close;
            EditorApplication.quitting += Close;
            CompilationPipeline.compilationStarted += _ => SessionState.SetString(Errors, "");
            CompilationPipeline.assemblyCompilationFinished += (_, messages) =>
            {
                string bad = string.Join("\n", messages.Where(m => m.type == CompilerMessageType.Error).Select(m => m.message).Take(8));
                if (bad.Length > 0) SessionState.SetString(Errors, (SessionState.GetString(Errors, "") + "\n" + bad).Trim());
            };
            OwlHooks.Device = OwlDevices.Show;
            OwlHooks.Leave = () => EditorApplication.ExitPlaymode();
            OwlHooks.HeavyCalls = OwlProfiler.Heavy;
            OwlHooks.Garbage = OwlProfiler.Garbage;
            // The Editor nearly stops when it is not the front window; a question from the service must not wait for a click.
            heart = new System.Threading.Timer(_ => Wake(), null, 50, 16);
            // Scripts were reloaded in the middle of our Play: the game has lost its memory, so there is nothing left to test in it.
            if (SessionState.GetBool(Began, false)) EditorApplication.delayCall += () => { if (EditorApplication.isPlaying) EditorApplication.ExitPlaymode(); };
            if (!EditorApplication.isPlayingOrWillChangePlaymode) EditorApplication.delayCall += Restore;   // after a crash, or a stop we did not see
        }

        private static volatile bool busy;
        private static bool reading;   // changed files are to be read at the next tick, once the answer is on its way

        private static void Wake()
        {
            // While playing for ReproOwl: every tick. Otherwise only when there is something to read.
            if (tick == null || !(busy || link != null && !link.Inbox.IsEmpty)) return;
            try { tick.Invoke(null, null); } catch (Exception) { }
        }

        private static void Close()
        {
            heart?.Dispose();
            link?.Dispose();
            link = null;
        }

        // ------------------------------------------------------------------ the line

        private static void Update()
        {
            if (reading) { reading = false; AssetDatabase.Refresh(); }
            busy = Playing || work != null || EditorApplication.isCompiling;
            double now = EditorApplication.timeSinceStartup;
            if (link == null || link.Lost)
            {
                if (greeted) { greeted = false; Changed?.Invoke(); }
                if (now < retryAt) return;
                retryAt = now + 3;
                link?.Dispose();
                link = new OwlLink(new Uri(Url.Replace("http://", "ws://") + "/editor"));
                told = "";
                return;
            }
            if (!link.Open) return;
            if (!greeted) { greeted = true; Hello(); Changed?.Invoke(); }
            while (link.Inbox.TryDequeue(out var m))
            {
                try { Take(m); }
                catch (Exception e) { Debug.LogException(e); Say("refused", ("id", Str(m, "id")), ("why", e.GetType().Name + ": " + e.Message)); }
            }
            Tell();
            if (work != null) Work();
        }

        private static void Say(string type, params (string, object)[] body)
        {
            var m = new Dictionary<string, object> { ["type"] = type };
            foreach (var (k, v) in body) m[k] = v;
            link?.Send(Json.Write(m));
        }

        private static string Str(Dictionary<string, object> m, string key) => m.TryGetValue(key, out object v) ? v as string ?? "" : "";

        private static void Hello()
        {
            Say("hello", ("path", Path.GetDirectoryName(Application.dataPath)), ("title", Application.productName), ("unity", Application.unityVersion), ("pid", System.Diagnostics.Process.GetCurrentProcess().Id),
                ("portrait", PlayerSettings.defaultInterfaceOrientation is UIOrientation.Portrait or UIOrientation.PortraitUpsideDown), ("target", EditorUserBuildSettings.activeBuildTarget.ToString()), ("new_input", NewInput), ("can", new List<object> { "refresh" }), ("devices", OwlDevices.List()));
        }

        public static bool NewInput =>
#if ENABLE_INPUT_SYSTEM
            true;
#else
            false;
#endif

        /// <summary>Said whenever it changes, and now and then so the service knows this Editor is alive.</summary>
        private static void Tell()
        {
            string state = EditorApplication.isPlaying || EditorApplication.isPlayingOrWillChangePlaymode ? "playing" : EditorApplication.isCompiling || EditorApplication.isUpdating ? "compiling" : "ready";
            string errors = EditorUtility.scriptCompilationFailed ? SessionState.GetString(Errors, "") is { Length: > 0 } e ? e : "Code đang có lỗi biên dịch" : "";
            string scene = SceneManager.GetActiveScene().name, now = state + "|" + errors + "|" + scene + "|" + Playing;
            if (now == told && EditorApplication.timeSinceStartup < beatAt) return;
            bool news = now != told;
            told = now;
            beatAt = EditorApplication.timeSinceStartup + 2;
            Say("state", ("state", state), ("mine", Playing), ("errors", errors), ("scene", scene));
            if (news) Changed?.Invoke();
        }

        private static void Take(Dictionary<string, object> m)
        {
            string id = Str(m, "id");
            switch (Str(m, "type"))
            {
                case "welcome": Project = Str(m, "project"); Changed?.Invoke(); break;
                case "play": Play(id, m); break;
                case "stop": if (Playing && EditorApplication.isPlaying) EditorApplication.ExitPlaymode(); break;
                case "scan":
                    if (work != null) { Say("refused", ("id", id), ("why", "Đang quét dở một lượt khác")); break; }
                    workId = id;
                    work = OwlModels.Scan(Str(m, "folder"), m.TryGetValue("only", out object o) && o is List<object> l ? l.OfType<string>().ToList() : null, (kind, body) => Say(kind, new (string, object)[] { ("id", workId) }.Concat(body).ToArray()));
                    break;
                case "refresh":
                    // Unity looks for changed files when its window comes forward. Code written by someone else has to be in before it is played.
                    if (EditorApplication.isPlayingOrWillChangePlaymode) { Say("refused", ("id", id), ("why", "Unity đang Play")); break; }
                    Say("refreshed", ("id", id));
                    busy = reading = true;   // delayCall never comes while the Editor is in the background
                    break;
                case "open": Open(Str(m, "asset"), Str(m, "object")); break;
                case "news": Changed?.Invoke(); break;
            }
        }

        /// <summary>Long work in slices, so the Editor stays usable.</summary>
        private static void Work()
        {
            double until = EditorApplication.timeSinceStartup + 0.03;
            try { while (EditorApplication.timeSinceStartup < until) if (!work.MoveNext()) { work = null; break; } }
            catch (Exception e) { work = null; Debug.LogException(e); Say("refused", ("id", workId), ("why", e.GetType().Name + ": " + e.Message)); }
        }

        /// <summary>Shows the developer the thing a finding is about.</summary>
        public static void Open(string asset, string path)
        {
            UnityEngine.Object o = asset.Length > 0 ? AssetDatabase.LoadMainAssetAtPath(asset) : null;
            if (o == null && path.Length > 0)
                o = Resources.FindObjectsOfTypeAll<Transform>().FirstOrDefault(t => t.gameObject.scene.IsValid() && OwlLayout.Path(t) == path)?.gameObject;
            if (o == null) return;
            Selection.activeObject = o;
            EditorGUIUtility.PingObject(o);
        }

        // ------------------------------------------------------------------ playing

        private static void Play(string id, Dictionary<string, object> m)
        {
            string why = EditorApplication.isPlayingOrWillChangePlaymode ? "Bạn đang Play trong Editor. Dừng Play rồi thử lại."
                : EditorApplication.isCompiling || EditorApplication.isUpdating ? "Unity đang biên dịch hoặc nhập file"
                : EditorUtility.scriptCompilationFailed ? "Code đang có lỗi biên dịch, chưa Play được"
                : work != null ? "Đang quét model"
                : !NewInput && !((List<object>)m["args"]).Contains("--reproowl-person") ? "Game đang dùng Input Manager cũ nên AI không bấm được. Vào Project Settings, Player, Active Input Handling, chọn Both rồi thử lại." : null;
            if (why != null) { Say("refused", ("id", id), ("why", why)); return; }
            var args = ((List<object>)m["args"]).OfType<string>().ToArray();
            Restore();   // anything an earlier session left behind
            bool fresh = args.Contains("--reproowl-fresh");
            string After(string name) => Array.IndexOf(args, name) is var at && at >= 0 && at + 1 < args.Length ? args[at + 1] : null;
            why = OwlSaves.PutAside(fresh, args.Contains("--reproowl-again"), After("--reproowl-slot") ?? "played", After("--reproowl-from"), After("--reproowl-keep"));
            if (why != null) { Say("refused", ("id", id), ("why", why)); return; }
            SceneAsset first = null;
            if (args.Contains("--reproowl-first-scene") && EditorBuildSettings.scenes.FirstOrDefault(s => s.enabled) is { } scene) first = AssetDatabase.LoadAssetAtPath<SceneAsset>(scene.path);
            string start = EditorSceneManager.playModeStartScene != null ? AssetDatabase.GetAssetPath(EditorSceneManager.playModeStartScene) : "";
            SessionState.SetString(Before, string.Join("\n", QualitySettings.vSyncCount, PlayerSettings.runInBackground, start, OwlDevices.Now(), UnityEditorInternal.ProfilerDriver.enabled));
            if (first != null) EditorSceneManager.playModeStartScene = first;
            PlayerSettings.runInBackground = true;
            if (args.Contains("--reproowl-profile")) OwlProfiler.On();
            SessionState.SetString(OwlArgs.Key, string.Join("\n", args.Select(a => a.Replace("\n", " "))));
            SessionState.SetBool(Mine, true);
            busy = true;
            int i = Array.IndexOf(args, "--reproowl-device");
            if (i >= 0 && i + 1 < args.Length) OwlDevices.Show(args[i + 1]);
            EditorApplication.EnterPlaymode();
            Say("going", ("id", id));
        }

        private static void PlayMode(PlayModeStateChange change)
        {
            if (change == PlayModeStateChange.EnteredPlayMode && Playing) SessionState.SetBool(Began, true);
            if (change == PlayModeStateChange.EnteredEditMode) Restore();
            told = "";
        }

        /// <summary>Puts everything back. Safe to call at any time: with nothing put aside it does nothing.</summary>
        private static void Restore()
        {
            if (EditorApplication.isPlayingOrWillChangePlaymode) return;
            string[] was = SessionState.GetString(Before, "").Split('\n');
            if (was.Length == 5)
            {
                QualitySettings.vSyncCount = int.Parse(was[0]);
                PlayerSettings.runInBackground = bool.Parse(was[1]);
                EditorSceneManager.playModeStartScene = was[2].Length > 0 ? AssetDatabase.LoadAssetAtPath<SceneAsset>(was[2]) : null;
                OwlDevices.Back(was[3]);
                OwlProfiler.Off(bool.Parse(was[4]));
            }
            SessionState.EraseString(Before);
            SessionState.EraseString(OwlArgs.Key);
            SessionState.EraseBool(Mine);
            SessionState.EraseBool(Began);
            OwlSaves.BringBack();
        }
    }
}
