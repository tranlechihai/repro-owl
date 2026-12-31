using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using TMPro;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace ReproOwl
{
    /// <summary>
    /// Any Unity game, with no code written for it. Reads what a player can see: the words on screen, what can be pressed (UI or
    /// objects in the world) and its colour. A profile can also name members to watch ("status=GameController.Model.Status"),
    /// which are read by reflection, never written.
    /// </summary>
    public class UniversalAdapter : GameAdapter
    {
        private const BindingFlags Any = BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance | BindingFlags.Static | BindingFlags.FlattenHierarchy;
        private readonly List<(string name, Type type, string[] path)> watched = new List<(string, Type, string[])>();
        private readonly Dictionary<Type, UnityEngine.Object> found = new Dictionary<Type, UnityEngine.Object>();
        private readonly List<Component> pressable = new List<Component>();
        private readonly List<RaycastResult> hits = new List<RaycastResult>();
        private readonly string project;
        private float lookAgain;

        public UniversalAdapter(string project, string watch)
        {
            this.project = project;
            foreach (string item in (watch ?? "").Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries))
            {
                string[] pair = item.Split(new[] { '=' }, 2), path = pair[pair.Length - 1].Trim().Split('.');
                Type type = AppDomain.CurrentDomain.GetAssemblies().SelectMany(Types).FirstOrDefault(t => t.Name == path[0]);
                if (type == null || path.Length < 2) Debug.LogError("ReproOwl: cannot watch " + item);
                else watched.Add((pair[0].Trim(), type, path.Skip(1).ToArray()));
            }
        }

        private static IEnumerable<Type> Types(Assembly a)
        {
            try { return a.GetTypes(); } catch (ReflectionTypeLoadException e) { return e.Types.Where(t => t != null); }
        }

        public override string Project => project;
        public override IEnumerable<string> Capabilities => new[] { "reset", "universal" };
        public override Transform Body => OwlMoves.Body(View);
        public override bool PassesThrough(GameObject ui) => OwlMoves.Steering.IsMatch(ui.name);

        public override void Facts(IDictionary<string, object> f)
        {
            f["paused"] = OwlAgent.GameScale == 0f;
            foreach (var (name, type, path) in watched)
            {
                object value = Read(type, path);
                if (value != null) f[name] = value is bool || value is int || value is long || value is float || value is double || value is byte ? value : value.ToString();
            }
            int n = 0;
            foreach (var (key, text) in Texts()) { if (++n > 40) break; f["text." + key] = text; }
        }

        private object Read(Type type, string[] path)
        {
            object at = null;
            if (typeof(UnityEngine.Object).IsAssignableFrom(type))
            {
                found.TryGetValue(type, out UnityEngine.Object known);
                if (known == null && Time.frameCount % 12 == 0 | !found.ContainsKey(type)) found[type] = known = UnityEngine.Object.FindFirstObjectByType(type);
                at = known;
            }
            try
            {
                Type here = type;
                foreach (string member in path)
                {
                    if (here == null) return null;
                    PropertyInfo p = here.GetProperty(member, Any);
                    FieldInfo field = p == null ? here.GetField(member, Any) : null;
                    if (p == null && field == null) return null;
                    bool shared = p != null ? p.GetGetMethod(true).IsStatic : field.IsStatic;
                    if (!shared && (at == null || at is UnityEngine.Object o && o == null)) return null;
                    at = p != null ? p.GetValue(at) : field.GetValue(at);
                    here = at?.GetType();
                }
                return at;
            }
            catch (Exception e) when (e is TargetInvocationException || e is ArgumentException) { return null; }
        }

        // ------------------------------------------------------------------ words on screen

        private static IEnumerable<(string, string)> Texts()
        {
            var seen = new Dictionary<string, int>();
            foreach (Graphic g in UnityEngine.Object.FindObjectsByType<Graphic>(FindObjectsInactive.Exclude, FindObjectsSortMode.InstanceID))
            {
                string text = g is TMP_Text tmp ? tmp.text : g is Text plain ? plain.text : null;
                if (string.IsNullOrWhiteSpace(text) || !g.isActiveAndEnabled || g.color.a < 0.1f || !Shown(g)) continue;
                text = System.Text.RegularExpressions.Regex.Replace(text, "<[^>]{1,40}>|\\s+", " ").Trim();
                if (text.Length > 120) text = text.Substring(0, 120);
                string key = g.name.Trim().Replace(' ', '_');
                seen.TryGetValue(key, out int n);
                seen[key] = n + 1;
                yield return (n == 0 ? key : key + "#" + (n + 1), text);
            }
        }

        private static readonly Vector3[] corners = new Vector3[4];

        private static bool Shown(Graphic g)
        {
            if (g.canvas == null) return false;
            float alpha = 1f;
            foreach (CanvasGroup group in g.GetComponentsInParent<CanvasGroup>()) { alpha *= group.alpha; if (group.ignoreParentGroups) break; }
            if (alpha < 0.1f) return false;
            Camera camera = g.canvas.rootCanvas.renderMode == RenderMode.ScreenSpaceOverlay ? null : g.canvas.rootCanvas.worldCamera;
            g.rectTransform.GetWorldCorners(corners);
            Vector2 a = RectTransformUtility.WorldToScreenPoint(camera, corners[0]), b = RectTransformUtility.WorldToScreenPoint(camera, corners[2]);
            return Mathf.Abs(b.x - a.x) > 1 && Mathf.Max(a.x, b.x) > 0 && Mathf.Min(a.x, b.x) < Screen.width && Mathf.Max(a.y, b.y) > 0 && Mathf.Min(a.y, b.y) < Screen.height;
        }

        // ------------------------------------------------------------------ what can be pressed besides buttons

        private void Look()
        {
            if (Time.realtimeSinceStartup < lookAgain) return;
            lookAgain = Time.realtimeSinceStartup + 0.4f;
            pressable.Clear();
            foreach (MonoBehaviour b in UnityEngine.Object.FindObjectsByType<MonoBehaviour>(FindObjectsInactive.Exclude, FindObjectsSortMode.None))
                if (b.isActiveAndEnabled && (b is IPointerClickHandler || b is IPointerDownHandler || Dragged(b)) && !(b is Selectable) && b.GetComponentInParent<Selectable>() == null && !(b is ScrollRect)) pressable.Add(b);
            usable.Clear();
            if (Body != null)
                foreach (MonoBehaviour b in UnityEngine.Object.FindObjectsByType<MonoBehaviour>(FindObjectsInactive.Exclude, FindObjectsSortMode.InstanceID))
                    if (b.isActiveAndEnabled && Useful(b.GetType()) && b.GetComponentInChildren<Collider>() != null && !b.transform.IsChildOf(Body)) usable.Add(b);
            pressable.Sort((a, b) => string.CompareOrdinal(Place(a.transform), Place(b.transform)));
        }

        private readonly List<MonoBehaviour> usable = new List<MonoBehaviour>();
        private static readonly Dictionary<Type, bool> useful = new Dictionary<Type, bool>();

        /// <summary>Scripts of the game's own whose name says a player can do something with the thing they sit on.</summary>
        private static bool Useful(Type t)
        {
            if (useful.TryGetValue(t, out bool known)) return known;
            string space = t.Namespace ?? "", all = t.Name + " " + string.Join(" ", t.GetInterfaces().Select(i => i.Name));
            return useful[t] = !space.StartsWith("Unity") && !space.StartsWith("TMPro") && space != nameof(ReproOwl) && System.Text.RegularExpressions.Regex.IsMatch(all, @"Interact|Usable|Pick.?up|Lootable|Openable|Collectible|(^|[a-z])(Door|Switch|Lever|Chest)($|[A-Z ])") && !System.Text.RegularExpressions.Regex.IsMatch(t.Name, "Interactor|Manager|Controller|System");
        }

        /// <summary>The words a script carries for the player, so it can be told apart from its neighbours.</summary>
        private static string Titled(MonoBehaviour b)
        {
            foreach (string name in new[] { "title", "displayName", "label", "prompt" })
                if (b.GetType().GetField(name, Any)?.GetValue(b) is string s && !string.IsNullOrWhiteSpace(s)) return s.Length > 60 ? s.Substring(0, 60) : s;
            return "";
        }

        private static bool Dragged(MonoBehaviour b) => (b is IDragHandler || b is IBeginDragHandler) && !(b is ScrollRect) && !(b is Selectable) && !(b is EventTrigger);

        private static string Place(Transform t)
        {
            var s = new StringBuilder();
            for (; t != null; t = t.parent) s.Insert(0, "/" + t.GetSiblingIndex().ToString("0000"));
            return s.ToString();
        }

        public override void Targets(List<WorldTarget> targets)
        {
            Look();
            var seen = new Dictionary<string, int>();
            foreach (Component c in pressable)
            {
                if (c == null || !c.gameObject.activeInHierarchy || Body != null && OwlMoves.Steering.IsMatch(c.name)) continue;
                seen.TryGetValue(c.name, out int n);
                seen[c.name] = n + 1;
                if (!Aim(c, out Vector2 at, out Vector3 point)) continue;
                targets.Add(new WorldTarget { id = n == 0 ? c.name : c.name + "#" + (n + 1), title = Describe(c), action = !(c is MonoBehaviour m && Dragged(m)) ? "tap" : c is IPointerClickHandler || c is IPointerDownHandler ? "tap+drag" : "drag", point = point, screen = at, reachable = true, prompt = "tap" });
            }
            Transform body = Body;
            if (body == null) return;
            foreach (MonoBehaviour b in usable)
            {
                if (b == null || !b.isActiveAndEnabled) continue;
                Vector3 middle = b.GetComponentInChildren<Collider>().bounds.center;
                float far = OwlObserver.Flat(middle - body.position).magnitude;
                if (far > 15f) continue;
                seen.TryGetValue(b.name, out int n);
                seen[b.name] = n + 1;
                targets.Add(new WorldTarget { id = n == 0 ? b.name : b.name + "#" + (n + 1), title = Titled(b), action = "use", point = middle, reachable = far < 2.2f, prompt = far < 2.2f ? "use" : "" });
            }
        }

        /// <summary>A point on screen where a press would really reach this object, or false when a player could not press it now.</summary>
        private bool Aim(Component c, out Vector2 at, out Vector3 point)
        {
            at = default;
            point = c.transform.position;
            Rect area;
            if (c.transform is RectTransform rect)
            {
                Canvas canvas = c.GetComponentInParent<Canvas>();
                Camera camera = canvas == null || canvas.rootCanvas.renderMode == RenderMode.ScreenSpaceOverlay ? null : canvas.rootCanvas.worldCamera;
                rect.GetWorldCorners(corners);
                area = Around(corners.Select(p => RectTransformUtility.WorldToScreenPoint(camera, p)));
            }
            else
            {
                Renderer[] drawn = c.GetComponentsInChildren<Renderer>();
                if (drawn.Length == 0 || View == null) return false;
                Bounds b = drawn[0].bounds;
                foreach (Renderer r in drawn) if (r.enabled && !(r is ParticleSystemRenderer)) b.Encapsulate(r.bounds);
                point = b.center;
                var points = new List<Vector2>();
                for (int i = 0; i < 8; i++)
                {
                    Vector3 v = View.WorldToScreenPoint(b.center + Vector3.Scale(b.extents, new Vector3((i & 1) * 2 - 1, (i & 2) - 1, (i & 4) / 2 - 1)));
                    if (v.z <= 0) return false;
                    points.Add(v);
                }
                area = Around(points);
            }
            foreach (Vector2 part in new[] { new Vector2(.5f, .5f), new Vector2(.35f, .5f), new Vector2(.65f, .5f), new Vector2(.5f, .35f), new Vector2(.5f, .65f) })
            {
                Vector2 p = new Vector2(Mathf.Lerp(area.xMin, area.xMax, part.x), Mathf.Lerp(area.yMin, area.yMax, part.y));
                if (p.x < 0 || p.y < 0 || p.x > Screen.width || p.y > Screen.height || EventSystem.current == null) continue;
                hits.Clear();
                EventSystem.current.RaycastAll(new PointerEventData(EventSystem.current) { position = p }, hits);
                if (hits.Count > 0 && hits[0].gameObject.transform.IsChildOf(c.transform)) { at = p; return true; }
            }
            return false;
        }

        private static Rect Around(IEnumerable<Vector2> points)
        {
            Vector2 a = Vector2.positiveInfinity, b = Vector2.negativeInfinity;
            foreach (Vector2 p in points) { a = Vector2.Min(a, p); b = Vector2.Max(b, p); }
            return Rect.MinMaxRect(a.x, a.y, b.x, b.y);
        }

        /// <summary>The colour and the words on it: "red, 20".</summary>
        private static string Describe(Component c)
        {
            var words = new List<string>();
            Graphic image = c.GetComponent<Graphic>();
            Color? colour = image != null ? image.color : Main(c.GetComponentsInChildren<Renderer>());
            if (colour != null) words.Add(Name(colour.Value));
            foreach (TMP_Text t in c.GetComponentsInChildren<TMP_Text>()) if (!string.IsNullOrWhiteSpace(t.text)) words.Add(t.text.Trim());
            foreach (Text t in c.GetComponentsInChildren<Text>()) if (!string.IsNullOrWhiteSpace(t.text)) words.Add(t.text.Trim());
            string all = string.Join(", ", words);
            return all.Length > 80 ? all.Substring(0, 80) : all;
        }

        private static readonly MaterialPropertyBlock block = new MaterialPropertyBlock();
        private static readonly int Base = Shader.PropertyToID("_BaseColor"), Plain = Shader.PropertyToID("_Color");

        /// <summary>The most telling colour: the largest part that is not grey.</summary>
        private static Color? Main(Renderer[] parts)
        {
            Color? best = null;
            float score = -1;
            foreach (Renderer r in parts)
            {
                if (!r.enabled || r is ParticleSystemRenderer || r.GetComponent<TMP_Text>() != null || r.sharedMaterial == null) continue;
                Color c = Tint(r);
                if (c.a < 0.1f) continue;
                Color.RGBToHSV(c, out _, out float s, out float v);
                Vector3 size = r.bounds.size;
                float mine = (0.1f + s * v) * (size.x * size.y + size.y * size.z + size.x * size.z);
                if (mine > score) { score = mine; best = c; }
            }
            return best;
        }

        /// <summary>The colour it is drawn with: set on this one material, on the renderer, or by the material itself.</summary>
        private static Color Tint(Renderer r)
        {
            r.GetPropertyBlock(block, 0);
            if (block.isEmpty) r.GetPropertyBlock(block);
            Material m = r.sharedMaterial;
            return block.HasColor(Base) ? block.GetColor(Base) : block.HasColor(Plain) ? block.GetColor(Plain) : m.HasColor(Base) ? m.GetColor(Base) : m.HasColor(Plain) ? m.GetColor(Plain) : Color.clear;
        }

        public static string Name(Color c)
        {
            Color.RGBToHSV(c, out float h, out float s, out float v);
            if (v < 0.2f) return "black";
            if (s < 0.16f) return v > 0.82f ? "white" : "grey";
            h *= 360;
            if (h < 14 || h >= 345) return s < 0.5f && v > 0.8f ? "pink" : "red";
            if (h < 42) return v < 0.65f ? "brown" : "orange";
            if (h < 68) return "yellow";
            if (h < 165) return "green";
            if (h < 198) return "cyan";
            if (h < 255) return "blue";
            return h < 295 ? "purple" : "pink";
        }

        // ------------------------------------------------------------------ a clean start

        /// <summary>
        /// Empties this game's own saves before the first scene. Only in a build that carries the QA name and the QA identifier, so
        /// a real player's save can never be the one that goes.
        /// </summary>
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.SubsystemRegistration)]
        private static void Fresh()
        {
            // In the Editor the developer's save is put aside and brought back by the Editor side (OwlSaves), never emptied here.
            if (Application.isEditor || !OwlArgs.Has("--reproowl-url") || !OwlArgs.Has("--reproowl-fresh")) return;
            if (!Application.productName.EndsWith(" QA") || !Application.identifier.EndsWith(".qa")) { Debug.LogError("ReproOwl: not a QA build, its saves are left alone."); return; }
            PlayerPrefs.DeleteAll();
            PlayerPrefs.Save();
            var folder = new DirectoryInfo(Application.persistentDataPath);
            if (!folder.Exists || !folder.Name.EndsWith(" QA")) return;
            foreach (FileInfo f in folder.GetFiles()) if (f.Name != "Player.log" && f.Name != "Player-prev.log") f.Delete();
            foreach (DirectoryInfo d in folder.GetDirectories()) d.Delete(true);
        }
    }
}
