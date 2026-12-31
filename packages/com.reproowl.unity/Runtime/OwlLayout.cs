using System.Collections.Generic;
using System.Linq;
using System.Text;
using TMPro;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace ReproOwl
{
    /// <summary>
    /// Measures the UI as it is drawn now: words that do not fit, buttons cut by the edge, under the notch, under something else, or too
    /// small for a finger. Measured, not guessed, so a finding holds until the layout changes.
    /// </summary>
    public static class OwlLayout
    {
        private static readonly Vector3[] corners = new Vector3[4];
        private static readonly List<RaycastResult> hits = new List<RaycastResult>();
        private const float FingerInch = 0.236f;   // 6 mm: below Apple's 44 pt (6.9 mm) and Google's 48 dp (7.6 mm)

        public static List<object> Check()
        {
            var found = new List<object>();
            Rect screen = new Rect(0, 0, Screen.width, Screen.height), safe = Screen.safeArea;
            float dpi = Screen.dpi;
            var buttons = new List<(Selectable s, Rect r)>();
            foreach (Selectable s in Selectable.allSelectablesArray)
            {
                if (!s.isActiveAndEnabled || !(s.transform is RectTransform rt) || !Visible(s.gameObject)) continue;
                // What a finger can hit is the graphic that takes the ray, which may be larger than the button's own rect.
                Rect r = Area(rt, s.targetGraphic != null && s.targetGraphic.raycastTarget ? s.targetGraphic.rectTransform : null);
                if (r.width < 2 || r.height < 2 || !r.Overlaps(screen)) continue;
                if (Sheet(r, screen)) continue;                           // a tap-anywhere sheet behind a dialog: meant to reach every edge and to be covered
                Rect seen = Clip(s.transform, r);
                if (seen.width < 2 || seen.height < 2) continue;          // scrolled away inside a list: not a fault
                GameObject top = Over(s.transform, r.center, screen, out bool behind);
                if (behind) continue;                                     // another page lies over it: not on show now
                bool scrolls = s.GetComponentInParent<ScrollRect>() != null;
                buttons.Add((s, r));
                if (!scrolls && Outside(r, screen, out float cut)) Add(found, "cut", s.transform, r, $"{cut:0}% nằm ngoài màn hình");
                else if (!scrolls && safe != screen && Outside(r, safe, out float under) && under > 8) Add(found, "notch", s.transform, r, $"{under:0}% nằm ngoài vùng an toàn");
                if (dpi > 60 && s.IsInteractable() && !(s is Scrollbar) && Mathf.Min(r.width, r.height) / dpi < FingerInch)
                    Add(found, "small", s.transform, r, $"{r.width / dpi * 25.4f:0.0} x {r.height / dpi * 25.4f:0.0} mm");
                if (s.IsInteractable() && !scrolls && top != null) Add(found, "covered", s.transform, r, "bị che bởi " + Path(top.transform));
            }
            for (int i = 0; i < buttons.Count; i++)
                for (int j = i + 1; j < buttons.Count; j++)
                {
                    var (a, ra) = buttons[i];
                    var (b, rb) = buttons[j];
                    if (a.transform.IsChildOf(b.transform) || b.transform.IsChildOf(a.transform) || a is Scrollbar || b is Scrollbar || !a.IsInteractable() || !b.IsInteractable()) continue;
                    if (a.GetComponentInParent<Canvas>() != b.GetComponentInParent<Canvas>()) continue;   // a dialog over a screen
                    Rect both = Rect.MinMaxRect(Mathf.Max(ra.xMin, rb.xMin), Mathf.Max(ra.yMin, rb.yMin), Mathf.Min(ra.xMax, rb.xMax), Mathf.Min(ra.yMax, rb.yMax));
                    if (both.width <= 0 || both.height <= 0) continue;
                    float share = both.width * both.height / Mathf.Min(ra.width * ra.height, rb.width * rb.height);
                    if (share > 0.15f && share < 0.95f) Add(found, "overlap", a.transform, ra, $"đè {share * 100:0}% lên {Path(b.transform)}");
                }
            foreach (Graphic g in Object.FindObjectsByType<Graphic>(FindObjectsInactive.Exclude, FindObjectsSortMode.InstanceID))
            {
                if (!g.isActiveAndEnabled || g.canvas == null || !Visible(g.gameObject) || g.color.a < 0.1f) continue;
                Rect r = Area(g.rectTransform);
                if (!r.Overlaps(screen) || Clip(g.transform, r).width < 2) continue;
                if (g is TMP_Text t && !string.IsNullOrWhiteSpace(t.text)) Words(found, t, r, screen, safe);
                else if (g is Text u && !string.IsNullOrWhiteSpace(u.text) && !u.resizeTextForBestFit)
                {
                    bool tall = u.verticalOverflow == VerticalWrapMode.Truncate && u.preferredHeight > u.rectTransform.rect.height + 2;
                    bool wide = u.horizontalOverflow == HorizontalWrapMode.Overflow && u.preferredWidth > u.rectTransform.rect.width * 1.02f + 2;
                    if (tall || wide) Add(found, "text", g.transform, r, "chữ không vừa khung", u.text);
                }
                else if (g is Image image && image.sprite == null && image.overrideSprite == null && Missing(image)) Add(found, "sprite", g.transform, r, "ảnh bị mất");
            }
            return found;
        }

        /// <summary>Where every button and text stands, as shares of the screen: what is compared between two versions of a game.</summary>
        public static Dictionary<string, float[]> Places()
        {
            var found = new Dictionary<string, float[]>();
            Rect screen = new Rect(0, 0, Screen.width, Screen.height);
            var all = new List<Component>(Selectable.allSelectablesArray);
            foreach (Graphic g in Object.FindObjectsByType<Graphic>(FindObjectsInactive.Exclude, FindObjectsSortMode.InstanceID))
                if ((g is TMP_Text || g is Text) && g.GetComponentInParent<Selectable>() == null && g.color.a > 0.1f) all.Add(g);
            foreach (Component c in all.OrderBy(c => Path(c.transform), System.StringComparer.Ordinal))
            {
                if (found.Count >= 160) break;
                if (!(c is Behaviour b) || !b.isActiveAndEnabled || !(c.transform is RectTransform rt) || !Visible(c.gameObject)) continue;
                Rect r = Area(rt);
                if (r.width < 2 || r.height < 2 || !r.Overlaps(screen) || Clip(c.transform, r).width < 2) continue;
                string path = Path(c.transform), id = path;
                for (int n = 2; found.ContainsKey(id); n++) id = path + "#" + n;
                found[id] = new[] { r.xMin / Screen.width, 1f - r.yMax / Screen.height, r.width / Screen.width, r.height / Screen.height };
            }
            return found;
        }

        private static void Words(List<object> found, TMP_Text t, Rect box, Rect screen, Rect safe)
        {
            string why = null;
            if (t.isTextTruncated) why = "chữ bị cắt bớt";
            else if (t.isTextOverflowing && t.overflowMode == TextOverflowModes.Ellipsis) why = "chữ bị thay bằng dấu ...";
            else if (t.isTextOverflowing && t.overflowMode == TextOverflowModes.Overflow)
            {
                // Overflowing its rect is only a fault when it leaves what it sits on.
                Rect words = Drawn(t);
                Graphic panel = t.transform.parent != null ? t.transform.parent.GetComponentInParent<Image>() : null;
                if (panel != null && words.width > 0)
                {
                    Rect on = Area(panel.rectTransform);
                    float out_ = Mathf.Max(on.xMin - words.xMin, words.xMax - on.xMax, on.yMin - words.yMin, words.yMax - on.yMax);
                    if (out_ > Mathf.Max(3, words.height * 0.15f / Mathf.Max(1, t.textInfo.lineCount))) why = "chữ tràn ra ngoài khung nền";
                }
            }
            if (why != null) Add(found, "text", t.transform, box, why, t.text);
            Rect drawn = Drawn(t);
            if (drawn.width > 1 && t.GetComponentInParent<ScrollRect>() == null)
            {
                if (Outside(drawn, screen, out float cut) && cut > 2) Add(found, "cut", t.transform, drawn, $"{cut:0}% chữ nằm ngoài màn hình", t.text);
                else if (safe != screen && Outside(drawn, safe, out float under) && under > 8) Add(found, "notch", t.transform, drawn, $"{under:0}% chữ nằm ngoài vùng an toàn", t.text);
            }
            if (t.font != null)
            {
                string plain = System.Text.RegularExpressions.Regex.Replace(t.text, "<[^>]{1,60}>", "");
                var lost = new HashSet<char>();
                foreach (char c in plain) if (!char.IsControl(c) && !char.IsSurrogate(c) && c > 32 && c != 0x200B && !t.font.HasCharacter(c, true)) lost.Add(c);
                if (lost.Count > 0) Add(found, "glyph", t.transform, box, "font thiếu chữ: " + new string(lost.Take(12).ToArray()), t.text);
            }
        }

        private static Rect Drawn(TMP_Text t)
        {
            Bounds b = t.textBounds;
            if (b.size.x <= 0 || b.size.x > 1e6f) return default;
            Camera camera = Cam(t.canvas);
            Vector2 a = Vector2.positiveInfinity, z = Vector2.negativeInfinity;
            for (int i = 0; i < 4; i++)
            {
                Vector3 local = new Vector3(i % 2 == 0 ? b.min.x : b.max.x, i < 2 ? b.min.y : b.max.y, 0);
                Vector2 p = RectTransformUtility.WorldToScreenPoint(camera, t.transform.TransformPoint(local));
                a = Vector2.Min(a, p); z = Vector2.Max(z, p);
            }
            return Rect.MinMaxRect(a.x, a.y, z.x, z.y);
        }

        /// <summary>A reference that points at nothing any more, as opposed to a plain coloured box.</summary>
        private static bool Missing(Image image)
        {
#if UNITY_EDITOR
            var p = new UnityEditor.SerializedObject(image).FindProperty("m_Sprite");
            return p != null && p.objectReferenceValue == null && p.objectReferenceInstanceIDValue != 0;
#else
            return false;
#endif
        }

        private static Camera Cam(Canvas c) => c == null || c.rootCanvas.renderMode == RenderMode.ScreenSpaceOverlay ? null : c.rootCanvas.worldCamera;

        private static Rect Area(RectTransform rt, RectTransform also = null)
        {
            Camera camera = Cam(rt.GetComponentInParent<Canvas>());
            Vector2 a = Vector2.positiveInfinity, b = Vector2.negativeInfinity;
            foreach (RectTransform one in new[] { rt, also })
            {
                if (one == null) continue;
                one.GetWorldCorners(corners);
                foreach (Vector3 c in corners) { Vector2 p = RectTransformUtility.WorldToScreenPoint(camera, c); a = Vector2.Min(a, p); b = Vector2.Max(b, p); }
            }
            return Rect.MinMaxRect(a.x, a.y, b.x, b.y);
        }

        /// <summary>What is left of it inside the masks above it.</summary>
        private static Rect Clip(Transform t, Rect r)
        {
            foreach (Component mask in t.GetComponentsInParent<Component>())
            {
                if (!(mask is RectMask2D || mask is Mask) || mask.transform == t) continue;
                Rect m = Area((RectTransform)mask.transform);
                r = Rect.MinMaxRect(Mathf.Max(r.xMin, m.xMin), Mathf.Max(r.yMin, m.yMin), Mathf.Min(r.xMax, m.xMax), Mathf.Min(r.yMax, m.yMax));
            }
            return r;
        }

        private static bool Outside(Rect r, Rect within, out float percent)
        {
            float w = Mathf.Max(0, Mathf.Min(r.xMax, within.xMax) - Mathf.Max(r.xMin, within.xMin)), h = Mathf.Max(0, Mathf.Min(r.yMax, within.yMax) - Mathf.Max(r.yMin, within.yMin));
            percent = 100f * (1f - w * h / Mathf.Max(1f, r.width * r.height));
            return percent > 1.5f;
        }

        private static bool Visible(GameObject g)
        {
            float alpha = 1f;
            foreach (CanvasGroup group in g.GetComponentsInParent<CanvasGroup>()) { alpha *= group.alpha; if (group.ignoreParentGroups) break; }
            return alpha > 0.1f;
        }

        /// <summary>What takes the finger meant for this button, or null. `behind`: a dialog or a page lies over the whole screen, and then covering is its job.</summary>
        private static GameObject Over(Transform button, Vector2 at, Rect screen, out bool behind)
        {
            behind = false;
            if (EventSystem.current == null) return null;
            hits.Clear();
            EventSystem.current.RaycastAll(new PointerEventData(EventSystem.current) { position = at }, hits);
            GameObject first = null;
            foreach (RaycastResult hit in hits)
            {
                Transform t = hit.gameObject.transform;
                if (t.IsChildOf(button) || button.IsChildOf(t)) break;
                if (t is RectTransform rt && Sheet(Area(rt), screen)) { behind = true; return null; }
                if (first == null && hit.gameObject.TryGetComponent(out Graphic g) && g.color.a > 0.05f) first = hit.gameObject;
            }
            return first;
        }

        private static bool Sheet(Rect r, Rect screen) => r.width >= screen.width * 0.9f && r.height >= screen.height * 0.9f;

        public static string Path(Transform t)
        {
            var s = new StringBuilder(t.name);
            for (Transform p = t.parent; p != null; p = p.parent) s.Insert(0, p.name + "/");
            return s.ToString();
        }

        private static void Add(List<object> found, string kind, Transform t, Rect r, string what, string text = null)
        {
            if (found.Count >= 60) return;
            found.Add(new Dictionary<string, object>
            {
                ["kind"] = kind, ["object"] = Path(t), ["what"] = what, ["text"] = text == null ? "" : text.Length > 80 ? text.Substring(0, 80) : text,
                ["rect"] = new[] { r.xMin / Screen.width, 1f - r.yMax / Screen.height, r.width / Screen.width, r.height / Screen.height },
            });
        }
    }
}
