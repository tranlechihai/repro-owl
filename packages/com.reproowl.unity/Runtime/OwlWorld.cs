using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace ReproOwl
{
    /// <summary>
    /// What cannot be so in a real place, measured on the things the camera sees now: hanging in the air with nothing near it, pushed into
    /// something solid, a body in its raw pose, a surface without a working shader, eyes inside a wall. A picture alone cannot tell a hook
    /// from a floating box; names and positions can. Reads only.
    /// </summary>
    public static class OwlWorld
    {
        private const float Far = 25f, Near = 0.04f, Prop = 3f;
        private const int Most = 12000;   // cut short, whatever held a lamp may be missing from the list and the lamp seems to hang
        private static readonly Collider[] around = new Collider[24];
        private static bool apart;   // looked at through a camera of our own, for which Unity keeps no record of what was visible

        private sealed class Thing { public Renderer r; public Bounds b; public int group; public bool held; public int solid; }   // solid: 0 not asked, 1 yes, 2 no

        public static Dictionary<string, object> Check(Camera view, Transform body, bool ghost = false)
        {
            apart = ghost;
            var found = new List<object>();
            var seen = new List<object>();
            if (view == null) return new Dictionary<string, object> { ["findings"] = found, ["seen"] = seen };
            Vector3 eye = view.transform.position;
            Plane[] sides = GeometryUtility.CalculateFrustumPlanes(view);
            var near = new List<Thing>();
            foreach (Renderer r in Object.FindObjectsByType<Renderer>(FindObjectsInactive.Exclude, FindObjectsSortMode.InstanceID))
            {
                if (!r.enabled || !(r is MeshRenderer || r is SkinnedMeshRenderer) || r.forceRenderingOff) continue;
                Bounds b = r.bounds;
                if (!Real(b.center) || !Real(b.size)) { Add(found, "place", r, view, "vị trí hoặc kích thước không phải là số", false); continue; }
                if (b.SqrDistance(eye) > (Far + Prop) * (Far + Prop)) continue;   // a little further than is judged, so what holds the last ones is known too
                near.Add(new Thing { r = r, b = b, group = near.Count });
                if (near.Count >= Most) break;
            }
            foreach (Thing t in near)
            {
                if (t.b.SqrDistance(eye) > Far * Far || !Shown(t.r, view) || !GeometryUtility.TestPlanesAABB(sides, t.b)) continue;
                Material[] all = t.r.sharedMaterials;
                if (all.Length == 0 || all.All(m => m == null)) Add(found, "surface", t.r, view, "không có vật liệu", true);
                else if (all.FirstOrDefault(m => m != null && (m.shader == null || m.shader.name == "Hidden/InternalErrorShader" || !m.shader.isSupported)) is Material bad) Add(found, "surface", t.r, view, "shader không chạy được: " + bad.name, true);
            }
            Loose(near, view, sides, body, found);
            Pushed(view, sides, body, found);
            foreach (Animator a in Object.FindObjectsByType<Animator>(FindObjectsInactive.Exclude, FindObjectsSortMode.InstanceID))
            {
                if (!a.isActiveAndEnabled || !a.isHuman || a.runtimeAnimatorController != null || a.hasBoundPlayables) continue;
                SkinnedMeshRenderer skin = a.GetComponentInChildren<SkinnedMeshRenderer>();
                if (skin != null && skin.enabled && Shown(skin, view) && skin.bounds.SqrDistance(eye) < Far * Far && GeometryUtility.TestPlanesAABB(sides, skin.bounds)) Add(found, "pose", skin, view, "nhân vật đứng ở tư thế gốc, không có hoạt ảnh nào chạy", true);
            }
            int touched = Physics.OverlapSphereNonAlloc(eye, view.nearClipPlane, around, view.cullingMask, QueryTriggerInteraction.Ignore);
            for (int i = 0; i < touched; i++)
            {
                Collider c = around[i];
                if (body != null && c.transform.IsChildOf(body.root) || view.transform.IsChildOf(c.transform)) continue;
                found.Add(One("inside", OwlLayout.Path(c.transform), "mắt người chơi nằm trong vật này, sẽ nhìn xuyên qua nó", null, 0f, true));
                break;
            }
            // Names for whoever looks at the picture, the largest on screen first. Rooms and floors say nothing.
            foreach (Thing t in near.Where(t => t.b.size.magnitude < 6f && Shown(t.r, view) && GeometryUtility.TestPlanesAABB(sides, t.b)).OrderByDescending(t => t.b.size.sqrMagnitude / Mathf.Max(0.1f, (t.b.center - eye).sqrMagnitude)).Take(80))
                if (Rect(t.b, view) is float[] rect) seen.Add(new Dictionary<string, object> { ["name"] = t.r.name, ["rect"] = rect, ["distance"] = Vector3.Distance(eye, t.b.center), ["held"] = Held(t, near, view, body) });
            return new Dictionary<string, object> { ["findings"] = found, ["seen"] = seen, ["looked_at"] = near.Count };
        }

        /// <summary>Things that touch each other hold each other. A group of small things that touches nothing large and nothing solid hangs in the air.</summary>
        private static void Loose(List<Thing> near, Camera view, Plane[] sides, Transform body, List<object> found)
        {
            int Top(int i) { while (near[i].group != i) i = near[i].group = near[near[i].group].group; return i; }
            var held = new bool[near.Count];
            // From left to right, so each thing meets only those it could touch.
            near.Sort((a, b) => a.b.min.x.CompareTo(b.b.min.x));
            for (int i = 0; i < near.Count; i++) { near[i].group = i; near[i].held = Longest(near[i].b) > Prop; }
            var open = new List<int>();
            for (int i = 0; i < near.Count; i++)
            {
                Bounds wide = near[i].b;
                wide.Expand(Near * 2f);
                float left = wide.min.x;
                for (int k = open.Count - 1; k >= 0; k--)
                {
                    Thing o = near[open[k]];
                    if (o.b.max.x < left) { open[k] = open[open.Count - 1]; open.RemoveAt(open.Count - 1); continue; }
                    if (o.held && near[i].held || !wide.Intersects(o.b)) continue;
                    if (o.held) near[i].held = true;        // what a wall or a floor holds needs no more looking
                    else if (near[i].held) o.held = true;
                    else near[Top(open[k])].group = Top(i);
                }
                open.Add(i);
            }
            for (int i = 0; i < near.Count; i++) if (near[i].held) held[Top(i)] = true;
            for (int i = 0; i < near.Count; i++)   // only those still in doubt are worth asking the physics about
                if (!held[Top(i)] && (Excused(near[i].r, view, body) || Solid(near[i]))) held[Top(i)] = true;
            var told = new HashSet<int>();
            for (int i = 0; i < near.Count; i++)
            {
                int top = Top(i);
                if (held[top] || near[i].b.SqrDistance(view.transform.position) > Far * Far || !Shown(near[i].r, view) || !GeometryUtility.TestPlanesAABB(sides, near[i].b) || !told.Add(top)) continue;
                Bounds all = near[i].b;
                for (int j = 0; j < near.Count; j++) if (Top(j) == top) all.Encapsulate(near[j].b);
                if (Longest(all) < 0.03f || Longest(all) > Prop) continue;
                float down = Physics.Raycast(new Vector3(all.center.x, all.min.y, all.center.z), Vector3.down, out RaycastHit floor, 50f, ~0, QueryTriggerInteraction.Ignore) ? floor.distance : -1f;
                Add(found, "floating", near[i].r, view, "không chạm vào vật nào quanh nó" + (down > 0 ? $", cách mặt dưới {down:0.00} m" : ""), false);
            }
        }

        /// <summary>
        /// For whoever doubts it by the picture: does something real hold this thing? Stricter than `Loose`: only solid surfaces at its own
        /// edge count, or small things that lean on one, never the wide box around a whole room.
        /// </summary>
        private static bool Held(Thing thing, List<Thing> near, Camera view, Transform body)
        {
            var group = new List<Thing> { thing };
            for (int i = 0; i < group.Count && i < 12; i++)
            {
                Thing t = group[i];
                if (t.solid == 0) t.solid = Excused(t.r, view, body) || Solid(t) ? 1 : 2;
                if (t.solid == 1) { thing.solid = 1; return true; }
                Bounds wide = t.b;
                wide.Expand(Near * 2f);
                foreach (Thing o in near)   // sorted from left to right by `Loose`
                {
                    if (o.b.min.x > wide.max.x) break;
                    if (!wide.Intersects(o.b)) continue;
                    if (Longest(o.b) > Prop) { if (Shortest(o.b) < 0.35f) { thing.solid = 1; return true; } }   // a ceiling or a wall that nobody gave a collider: its box is as thin as it is, so touching the box is touching it
                    else if (!group.Contains(o)) group.Add(o);
                }
            }
            return false;
        }

        /// <summary>Things that are allowed to hang: moving by themselves, in the player's hands, glowing or see-through, or words.</summary>
        private static bool Excused(Renderer r, Camera view, Transform body)
        {
            Transform t = r.transform;
            if (t.IsChildOf(view.transform) || body != null && t.IsChildOf(body)) return true;
            Rigidbody mass = r.GetComponentInParent<Rigidbody>();
            if (mass != null && !mass.isKinematic && !mass.IsSleeping()) return true;
            if (r.GetComponentInParent<Animator>() != null || r.GetComponentInParent<Animation>() != null || r.GetComponent("TextMeshPro") != null) return true;
            Material m = r.sharedMaterial;
            return m == null || m.renderQueue >= 2450;
        }

        private static bool Solid(Thing t)
        {
            int n = Physics.OverlapBoxNonAlloc(t.b.center, t.b.extents + Vector3.one * Near, around, Quaternion.identity, ~0, QueryTriggerInteraction.Ignore);
            if (n == around.Length) return true;   // too much around it to be hanging free
            for (int i = 0; i < n; i++)
                if (!around[i].transform.IsChildOf(t.r.transform) && !t.r.transform.IsChildOf(around[i].transform)) return true;
            return false;
        }

        /// <summary>Only things with weight: scenery is often pushed into scenery on purpose.</summary>
        private static void Pushed(Camera view, Plane[] sides, Transform body, List<object> found)
        {
            foreach (Rigidbody mass in Object.FindObjectsByType<Rigidbody>(FindObjectsInactive.Exclude, FindObjectsSortMode.InstanceID))
            {
                if (mass.isKinematic || (mass.position - view.transform.position).sqrMagnitude > Far * Far || body != null && mass.transform.IsChildOf(body.root)) continue;
                Renderer r = mass.GetComponentInChildren<Renderer>();
                Collider own = mass.GetComponentInChildren<Collider>();
                if (r == null || own == null || own.isTrigger || !Shown(r, view) || !GeometryUtility.TestPlanesAABB(sides, r.bounds)) continue;
                int n = Physics.OverlapBoxNonAlloc(own.bounds.center, own.bounds.extents, around, Quaternion.identity, ~0, QueryTriggerInteraction.Ignore);
                for (int i = 0; i < n; i++)
                {
                    Collider other = around[i];
                    if (other.attachedRigidbody == mass || Physics.GetIgnoreCollision(own, other) || Physics.GetIgnoreLayerCollision(own.gameObject.layer, other.gameObject.layer)) continue;
                    if (own is MeshCollider mine && !mine.convex || other is MeshCollider its && !its.convex) continue;
                    if (!Physics.ComputePenetration(own, own.transform.position, own.transform.rotation, other, other.transform.position, other.transform.rotation, out _, out float deep)) continue;
                    if (deep < 0.05f || deep < Shortest(own.bounds) * 0.25f) continue;
                    Add(found, "pushed", r, view, $"lún {deep * 100:0} cm vào {other.name}", true);
                    break;
                }
            }
        }

        private static bool Shown(Renderer r, Camera view) => (view.cullingMask & (1 << r.gameObject.layer)) != 0 && (apart || r.isVisible);

        /// <summary>Is there a free line from the eye to some part of it? What a wall hides nobody can complain about.</summary>
        private static bool Open(Bounds b, Transform t, Vector3 eye)
        {
            if (b.Contains(eye)) return true;
            for (int i = 0; i < 5; i++)
            {
                Vector3 p = b.center + (i == 0 ? Vector3.zero : Vector3.Scale(b.extents, new Vector3(i < 3 ? 0.7f : -0.7f, i % 2 == 0 ? 0.7f : -0.7f, i < 3 ? 0.7f : -0.7f)));
                if (!Physics.Linecast(eye, p, out RaycastHit hit, ~0, QueryTriggerInteraction.Ignore) || hit.transform.IsChildOf(t) || t.IsChildOf(hit.transform) || b.Contains(hit.point) || (hit.point - p).sqrMagnitude < 0.01f) return true;
            }
            return false;
        }
        private static bool Real(Vector3 v) => !(float.IsNaN(v.x + v.y + v.z) || float.IsInfinity(v.x + v.y + v.z) || v.sqrMagnitude > 1e12f);
        private static float Longest(Bounds b) => Mathf.Max(b.size.x, b.size.y, b.size.z);
        private static float Shortest(Bounds b) => Mathf.Min(b.size.x, b.size.y, b.size.z);

        internal static float[] Rect(Bounds b, Camera view)
        {
            Vector2 a = Vector2.positiveInfinity, z = Vector2.negativeInfinity;
            for (int i = 0; i < 8; i++)
            {
                Vector3 p = view.WorldToViewportPoint(b.center + Vector3.Scale(b.extents, new Vector3((i & 1) == 0 ? -1 : 1, (i & 2) == 0 ? -1 : 1, (i & 4) == 0 ? -1 : 1)));
                if (p.z <= 0) return null;
                a = Vector2.Min(a, p); z = Vector2.Max(z, p);
            }
            a = Vector2.Max(a, Vector2.zero); z = Vector2.Min(z, Vector2.one);
            return z.x - a.x < 0.004f || z.y - a.y < 0.004f ? null : new[] { a.x, 1f - z.y, z.x - a.x, z.y - a.y };
        }

        private static void Add(List<object> found, string kind, Renderer r, Camera view, string what, bool sure)
        {
            if (found.Count >= 40) return;
            float[] rect = kind == "place" ? null : Rect(r.bounds, view);
            if (kind != "place" && !Open(r.bounds, r.transform, view.transform.position)) return;
            if (rect == null && kind != "place") return;   // too far or too small for a player to notice
            found.Add(One(kind, OwlLayout.Path(r.transform), what, rect, kind == "place" ? 0f : Vector3.Distance(view.transform.position, r.bounds.center), sure));
        }

        private static Dictionary<string, object> One(string kind, string path, string what, float[] rect, float away, bool sure) =>
            new Dictionary<string, object> { ["kind"] = kind, ["object"] = path, ["what"] = what, ["rect"] = rect, ["distance"] = away, ["sure"] = sure };
    }
}
