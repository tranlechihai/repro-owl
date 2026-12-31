using System.Collections.Generic;
using System.Reflection;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.SceneManagement;
using UnityEngine.UI;

namespace ReproOwl
{
    /// <summary>Reads the running game: scene, facts, what can be pressed, what can be reached. Never changes it.</summary>
    public sealed class OwlObserver
    {
        private readonly GameAdapter game;
        private readonly List<RaycastResult> hits = new List<RaycastResult>();
        private readonly Vector3[] corners = new Vector3[4];
        private readonly List<WorldTarget> targets = new List<WorldTarget>();
        private string signature = "";
        public int Revision { get; private set; }
        public Dictionary<string, object> Last { get; private set; }

        public OwlObserver(GameAdapter game) { this.game = game; }

        /// <summary>Reads everything again; true when something other than positions and clocks changed.</summary>
        public bool Refresh()
        {
            var facts = new SortedDictionary<string, object>(System.StringComparer.Ordinal);
            string adapterError = null;
            try { game.Facts(facts); }
            catch (System.Exception e) { adapterError = e.GetType().Name + ": " + e.Message; }
            // JSON has no word for these, and a broken number is exactly what a tester must not miss.
            foreach (string k in new List<string>(facts.Keys))
                if (facts[k] is float f && (float.IsNaN(f) || float.IsInfinity(f)) || facts[k] is double d && (double.IsNaN(d) || double.IsInfinity(d))) facts[k] = System.Convert.ToString(facts[k], System.Globalization.CultureInfo.InvariantCulture);
            List<object> ui = Ui(out string uiIds);
            var scenes = new List<object>();
            for (int i = 0; i < SceneManager.sceneCount; i++) scenes.Add(SceneManager.GetSceneAt(i).name);
            string scene = SceneManager.GetActiveScene().name;
            string now = scene + "|" + Json.Write(facts) + "|" + uiIds;
            bool changed = now != signature;
            if (changed) { signature = now; Revision++; }
            Last = new Dictionary<string, object>
            {
                ["scene"] = scene, ["scenes"] = scenes, ["facts"] = facts, ["ui"] = ui, ["objects"] = World(),
                ["viewport"] = new[] { Screen.width, Screen.height }, ["player"] = Pose(),
            };
            if (adapterError != null) Last["adapter_error"] = adapterError;
            return changed;
        }

        private object Pose()
        {
            Transform body = game.Body;
            Camera view = game.View;
            if (body == null || view == null) return null;
            Vector3 p = body.position, angles = view.transform.eulerAngles;
            return new Dictionary<string, object> { ["pos"] = new[] { p.x, p.y, p.z }, ["yaw"] = angles.y, ["pitch"] = Mathf.DeltaAngle(0, angles.x) };
        }

        private List<object> World()
        {
            var found = new List<object>();
            Camera view = game.View;
            if (view == null) return found;
            foreach (WorldTarget t in Targets())
            {
                Vector3 v = t.screen != null ? new Vector3(t.screen.Value.x / Screen.width, t.screen.Value.y / Screen.height, 1f) : view.WorldToViewportPoint(t.point);
                bool inView = v.z > 0 && v.x > 0 && v.x < 1 && v.y > 0 && v.y < 1;
                found.Add(new Dictionary<string, object>
                {
                    ["id"] = t.id, ["title"] = t.title, ["action"] = t.action, ["in_view"] = inView, ["reachable"] = t.reachable, ["prompt"] = t.prompt,
                    ["xy"] = inView ? new[] { v.x, 1f - v.y } : null, ["point"] = new[] { t.point.x, t.point.y, t.point.z },
                    ["distance"] = game.Body != null ? Flat(t.point - game.Body.position).magnitude : v.z,
                });
            }
            return found;
        }

        public List<WorldTarget> Targets()
        {
            targets.Clear();
            try { game.Targets(targets); } catch (System.Exception) { targets.Clear(); }
            return targets;
        }

        public WorldTarget Target(string id) => Targets().Find(t => t.id == id);
        public static Vector3 Flat(Vector3 v) => new Vector3(v.x, 0, v.z);

        private List<object> Ui(out string ids)
        {
            var list = new List<object>();
            var seen = new Dictionary<string, int>();
            var all = new System.Text.StringBuilder();
            Selectable[] selectables = Selectable.allSelectablesArray;
            System.Array.Sort(selectables, (a, b) => string.CompareOrdinal(a.name, b.name));
            foreach (Selectable s in selectables)
            {
                if (s == null || !s.isActiveAndEnabled || !(s.transform is RectTransform rect)) continue;
                Rect r = ScreenRect(rect);
                if (r.width < 2 || r.height < 2 || r.xMax < 0 || r.yMax < 0 || r.xMin > Screen.width || r.yMin > Screen.height) continue;
                string id = s.name;
                seen.TryGetValue(id, out int n);
                seen[id] = n + 1;
                if (n > 0) id += "#" + (n + 1);
                bool on = s.IsInteractable();
                Vector2 centre = OwlInput.FromScreen(r.center);
                GameObject top = Top(r.center);
                bool covered = top == null || !top.transform.IsChildOf(s.transform);
                list.Add(new Dictionary<string, object>
                {
                    ["id"] = id, ["text"] = TextOf(s.gameObject), ["interactable"] = on, ["covered"] = covered, ["xy"] = new[] { centre.x, centre.y },
                    ["size"] = new[] { r.width / Screen.width, r.height / Screen.height },
                });
                all.Append(id).Append(on ? '+' : '-').Append(covered ? 'c' : 'o').Append(';');
            }
            ids = all.ToString();
            return list;
        }

        private Rect ScreenRect(RectTransform rect)
        {
            Canvas canvas = rect.GetComponentInParent<Canvas>();
            Camera camera = canvas == null ? null : canvas.rootCanvas.renderMode == RenderMode.ScreenSpaceOverlay ? null : canvas.rootCanvas.worldCamera;
            rect.GetWorldCorners(corners);
            Vector2 a = RectTransformUtility.WorldToScreenPoint(camera, corners[0]), b = a;
            for (int i = 1; i < 4; i++) { Vector2 p = RectTransformUtility.WorldToScreenPoint(camera, corners[i]); a = Vector2.Min(a, p); b = Vector2.Max(b, p); }
            return Rect.MinMaxRect(a.x, a.y, b.x, b.y);
        }

        public GameObject Top(Vector2 screen)
        {
            if (EventSystem.current == null) return null;
            hits.Clear();
            EventSystem.current.RaycastAll(new PointerEventData(EventSystem.current) { position = screen }, hits);
            return hits.Count > 0 ? hits[0].gameObject : null;
        }

        /// <summary>What a press here would really land on: UI first, then the world behind a pass-through pad.</summary>
        public string Hit(Vector2 screen)
        {
            GameObject top = Top(screen);
            if (top != null && !game.PassesThrough(top))
            {
                Selectable owner = top.GetComponentInParent<Selectable>();
                GameObject handler = owner != null ? owner.gameObject : ExecuteEvents.GetEventHandler<IPointerClickHandler>(top);
                return "ui:" + (handler != null ? handler.name : top.name);
            }
            string world = game.WorldHit(screen);
            return world != null ? "world:" + world : null;
        }

        private static string TextOf(GameObject root)
        {
            Text plain = root.GetComponentInChildren<Text>();
            if (plain != null) return plain.text;
            foreach (Component c in root.GetComponentsInChildren<Component>())
            {
                if (c == null || !c.GetType().Name.StartsWith("TextMeshPro")) continue;
                PropertyInfo text = c.GetType().GetProperty("text");
                if (text != null) return text.GetValue(c) as string ?? "";
            }
            return "";
        }
    }
}
