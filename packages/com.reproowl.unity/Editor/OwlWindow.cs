using System;
using System.Collections.Generic;
using System.Linq;
using System.Net.Http;
using System.Text;
using System.Threading.Tasks;
using UnityEditor;
using UnityEngine;
using UnityEngine.UIElements;

namespace ReproOwl.Editor
{
    /// <summary>ReproOwl inside Unity: say what to test, watch the AI play, go through what it found. The rest is one click away in the browser.</summary>
    public sealed class OwlWindow : EditorWindow
    {
        private const string Devices = "ReproOwl.Devices";
        private static readonly HttpClient http = new HttpClient { Timeout = TimeSpan.FromSeconds(20) };
        private static readonly Dictionary<string, string> kinds = new Dictionary<string, string> { ["ui"] = "Giao diện", ["perf"] = "Hiệu năng", ["model"] = "Model 3D", ["logic"] = "Logic", ["look"] = "Hình ảnh", ["error"] = "Console" };
        private static readonly Dictionary<string, string> states = new Dictionary<string, string> { ["open"] = "", ["sent"] = "đã giao Claude", ["fixed"] = "chờ test lại" };

        private VisualElement dot, chips, live, list;
        private Label status, message, count, noList;
        private TextField wish;
        private SliderInt minutes;
        private Button go, models, stop;
        private string running = "", shown = "", shownLive = "";
        private bool asking;
        private HashSet<string> picked;

        [MenuItem("ReproOwl/Mở cửa sổ test %#&o", priority = 0)]
        public static void Open() => GetWindow<OwlWindow>("ReproOwl").minSize = new Vector2(320, 380);

        [MenuItem("ReproOwl/Mở trang kết quả", priority = 1)]
        public static void Web() => Application.OpenURL(OwlEditor.Url);

        [MenuItem("ReproOwl/Build bản QA cho macOS…", priority = 20)]
        public static void Build()
        {
            string path = EditorUtility.SaveFilePanel("Bản QA", "", PlayerSettings.productName + " QA", "app");
            if (path.Length > 0) EditorApplication.delayCall += () => QaBuild.Mac(path, true);
        }

        private static T Make<T>(string classes, params VisualElement[] children) where T : VisualElement, new()
        {
            var e = new T();
            foreach (string c in classes.Split(' ')) if (c.Length > 0) e.AddToClassList(c);
            foreach (VisualElement c in children) e.Add(c);
            return e;
        }

        private static Label Say(string text, string classes = "")
        {
            var l = Make<Label>(classes);
            l.text = text;
            return l;
        }

        private static Button Press(string text, string classes, Action does)
        {
            var b = Make<Button>(classes);
            b.text = text;
            b.clicked += does;
            return b;
        }

        private void CreateGUI()
        {
            shown = shownLive = "";
            picked = new HashSet<string>(EditorPrefs.GetString(Devices, "").Split('\n').Where(d => d.Length > 0));
            var sheet = AssetDatabase.LoadAssetAtPath<StyleSheet>("Packages/com.reproowl.unity/Editor/OwlWindow.uss");
            if (sheet != null) rootVisualElement.styleSheets.Add(sheet);
            rootVisualElement.AddToClassList("owl");

            dot = Make<VisualElement>("dot");
            status = Say("Đang tìm dịch vụ ReproOwl", "grow");
            rootVisualElement.Add(Make<VisualElement>("bar", dot, status, Press("Trang kết quả", "", Web)));

            wish = Make<TextField>("wish");
            wish.multiline = true;
            wish.value = SessionState.GetString("ReproOwl.Wish", "");
            wish.textEdition.placeholder = "Ví dụ: vừa sửa màn cửa hàng, thử mua khi không đủ tiền";
            wish.RegisterValueChangedCallback(e => SessionState.SetString("ReproOwl.Wish", e.newValue));
            minutes = new SliderInt("Số phút", 2, 60) { value = EditorPrefs.GetInt("ReproOwl.Minutes", 8), showInputField = true };
            minutes.RegisterValueChangedCallback(e => EditorPrefs.SetInt("ReproOwl.Minutes", e.newValue));
            go = Press("AI test game", "go", () => Start(false));
            models = Press("Soi model 3D", "side", () => Start(true));
            stop = Press("Dừng", "side", () => Post("/api/runs/" + running + "/stop", new Dictionary<string, object> { ["reason"] = "Dừng từ Unity" }));
            chips = Make<VisualElement>("wrap");
            live = Make<VisualElement>("live");
            message = Say("", "say quiet");
            count = Say("Lỗi đang mở", "head");
            noList = Say("Chưa có lỗi nào.", "quiet");
            list = new VisualElement();

            var scroll = Make<ScrollView>("scroll", Say("Muốn thử gì?", "head"), wish, Say("Soi giao diện trên máy", "quiet"), chips, minutes,
                Make<VisualElement>("row", go, stop, models), message, live, count, noList, list);
            rootVisualElement.Add(scroll);
            Chips(picked.ToList());
            rootVisualElement.schedule.Execute(Refresh).Every(1200);
            Refresh();
        }

        // ------------------------------------------------------------------ talking to the service

        private static async Task<Dictionary<string, object>> Get(string path)
        {
            HttpResponseMessage answer = await http.GetAsync(OwlEditor.Url + path);
            return Json.Read(await answer.Content.ReadAsStringAsync()) as Dictionary<string, object>;
        }

        private async void Post(string path, Dictionary<string, object> body, Action<Dictionary<string, object>> then = null)
        {
            try
            {
                HttpResponseMessage answer = await http.PostAsync(OwlEditor.Url + path, new StringContent(Json.Write(body), Encoding.UTF8, "application/json"));
                var m = Json.Read(await answer.Content.ReadAsStringAsync()) as Dictionary<string, object>;
                message.text = answer.IsSuccessStatusCode ? "" : Text(m, "detail");
                if (answer.IsSuccessStatusCode) then?.Invoke(m);
            }
            catch (Exception e) when (e is HttpRequestException || e is TaskCanceledException) { message.text = "Dịch vụ ReproOwl không trả lời."; }
            Refresh();
        }

        private static string Text(Dictionary<string, object> m, string key) => m != null && m.TryGetValue(key, out object v) && v != null ? v.ToString() : "";
        private static List<Dictionary<string, object>> Many(Dictionary<string, object> m, string key) => m.TryGetValue(key, out object v) && v is List<object> l ? l.OfType<Dictionary<string, object>>().ToList() : new List<Dictionary<string, object>>();

        private void Start(bool scan)
        {
            // Unsaved scenes are the developer's business: what is tested is what is open, so nothing is saved here.
            Post("/api/test", new Dictionary<string, object> { ["project_id"] = OwlEditor.Project, ["wish"] = wish.value ?? "", ["minutes"] = minutes.value, ["models"] = scan, ["devices"] = picked.Cast<object>().ToList() });
        }

        // ------------------------------------------------------------------ showing it

        private async void Refresh()
        {
            if (asking) return;
            bool on = OwlEditor.Connected && OwlEditor.Project.Length > 0;
            if (!on)
            {
                Dot("bad", "Chưa thấy dịch vụ ReproOwl. Chạy ./owl up trong thư mục ReproOwl.");
                Can(false, false, false);
                live.style.display = DisplayStyle.None;
                return;
            }
            asking = true;
            Dictionary<string, object> m = null;
            try { m = await Get("/api/window?project=" + Uri.EscapeDataString(OwlEditor.Project)); }
            catch (Exception e) when (e is HttpRequestException || e is TaskCanceledException || e is FormatException) { }
            finally { asking = false; }
            if (m == null || !m.ContainsKey("ai")) return;

            var ai = (Dictionary<string, object>)m["ai"];
            bool ready = Text(ai, "state") == "ready";
            Dot(ready ? "good" : "warn", ready ? "Đã nối. AI: " + Text(ai, "model") : "Đã nối Unity, chưa nối AI. Mở Trang kết quả, mục AI.");
            var jobs = Many(m, "live");
            running = jobs.Count > 0 ? Text(jobs[0], "run_id") : "";
            Can(ready && running.Length == 0, running.Length == 0, running.Length > 0);
            if (picked.Count == 0 && m.TryGetValue("suggested", out object s) && s is List<object> names && names.Count > 0)
            {
                picked = new HashSet<string>(names.OfType<string>());
                Chips(picked.ToList());
            }
            Live(jobs, Text(m, "queued"));
            Problems(Many(m, "problems"));
        }

        private void Can(bool test, bool scan, bool halt)
        {
            go.SetEnabled(test);
            models.SetEnabled(scan);
            stop.style.display = halt ? DisplayStyle.Flex : DisplayStyle.None;
        }

        private void Dot(string mood, string text)
        {
            foreach (string c in new[] { "good", "warn", "bad" }) dot.EnableInClassList("dot-" + c, c == mood);
            status.text = text;
        }

        private void Chips(List<string> names)
        {
            chips.Clear();
            foreach (string n in names)
            {
                Button b = null;
                b = Press(n.Replace("Apple ", "").Replace(" generation", ""), "chip", () =>
                {
                    if (!picked.Remove(n)) picked.Add(n);
                    b.EnableInClassList("chip-on", picked.Contains(n));
                    EditorPrefs.SetString(Devices, string.Join("\n", picked));
                });
                b.EnableInClassList("chip-on", picked.Contains(n));
                chips.Add(b);
            }
            chips.Add(Press("Thêm máy", "chip", () =>
            {
                var menu = new GenericMenu();
                foreach (string n in OwlDevices.List().OfType<Dictionary<string, object>>().Select(d => Text(d, "name")).OrderBy(n => n))
                    menu.AddItem(new GUIContent(n.Split(' ')[0] + "/" + n), picked.Contains(n), () =>
                    {
                        if (!picked.Remove(n)) picked.Add(n);
                        EditorPrefs.SetString(Devices, string.Join("\n", picked));
                        Chips(names.Union(picked).ToList());
                    });
                menu.ShowAsContext();
            }));
        }

        private void Live(List<Dictionary<string, object>> jobs, string queued)
        {
            live.style.display = jobs.Count > 0 ? DisplayStyle.Flex : DisplayStyle.None;
            string now = Json.Write(jobs) + queued;
            if (now == shownLive) return;
            shownLive = now;
            live.Clear();
            foreach (var j in jobs)
            {
                live.Add(Say(Text(j, "step") is { Length: > 0 } s ? s : "Đang chuẩn bị", "live-step"));
                live.Add(Say(Text(j, "run_id") + ", đã soi " + Text(j, "screens") + " màn, thấy " + Text(j, "found") + " vấn đề", "quiet"));
                foreach (var t in Many(j, "thoughts")) live.Add(Say(Text(t, "why") is { Length: > 0 } why ? why : Text(t, "do"), "thought quiet"));
            }
        }

        private void Problems(List<Dictionary<string, object>> all)
        {
            string now = Json.Write(all);
            if (now == shown) return;
            shown = now;
            count.text = all.Count > 0 ? "Lỗi đang mở (" + all.Count + ")" : "Lỗi đang mở";
            noList.style.display = all.Count == 0 ? DisplayStyle.Flex : DisplayStyle.None;
            list.Clear();
            foreach (var p in all)
            {
                string id = Text(p, "id"), state = Text(p, "status"), severity = Text(p, "severity"), kind = Text(p, "kind");
                string about = (kinds.TryGetValue(kind, out string k) ? k : "Logic") + (p.TryGetValue("sure", out object sure) && sure is false ? ", AI nghi ngờ" : "") + (states.TryGetValue(state, out string st) && st.Length > 0 ? ", " + st : "");
                var acts = Make<VisualElement>("acts", Press("Xem", "act", () => Application.OpenURL(OwlEditor.Url + "/#/issues/" + id)));
                if (Text(p, "where").Length > 0) acts.Add(Press("Chọn trong Unity", "act", () => Post("/api/issues/" + id + "/show", new Dictionary<string, object>())));
                var loop = p.TryGetValue("loop", out object l) ? l as Dictionary<string, object> : null;
                bool working = loop != null && loop.TryGetValue("working", out object w) && w is true, asking = loop != null && loop.TryGetValue("asking", out object a) && a is true;
                if (working) about = Text(loop, "says") is { Length: > 0 } says ? says : Text(loop, "stage") == "claude" ? "Claude đang sửa" : "Đang trong vòng sửa";
                if (asking) about = "Claude chờ bạn trả lời: " + Text(loop, "said");
                if (!working && !asking) acts.Add(Press("Giao Claude sửa", "act", () => Post("/api/loop", new Dictionary<string, object> { ["ids"] = new List<object> { id } })));
                if (!working) acts.Add(Press("Đã sửa, test lại", "act", () => Post("/api/issues/" + id + "/fixed", new Dictionary<string, object> { ["note"] = "Đánh dấu đã sửa từ Unity" })));
                list.Add(Make<VisualElement>("problem", Make<VisualElement>("row", Say(severity, "mark mark-" + severity), Say(Text(p, "title"), "problem-title")), Make<VisualElement>("row", Say("", "mark"), Say(about, "quiet")), acts));
            }
        }
    }
}
