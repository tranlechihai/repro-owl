using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.Rendering;

namespace ReproOwl
{
    /// <summary>
    /// A second pair of eyes that needs no walking: goes through every place the player could reach and looks all round, while the game goes on
    /// undisturbed on the screen. Draws into a picture of its own, touches nothing, and measures the world at each stop.
    /// </summary>
    public sealed class OwlGhost : MonoBehaviour
    {
        public const int Looks = 6;
        private const int Wide = 800;
        private const float Apart = 3.2f;

        public string folder;
        public Action<string, Dictionary<string, object>> report;
        public Action<float> excuse;
        public OwlMap Map { get; private set; }
        public bool Busy { get; private set; }
        public Transform Body { get; private set; }
        private int run, waiting;
        private Camera eye;
        private RenderTexture page;
        private float walkedAt, measuredAt;
        private string round;   // each look round keeps its own pictures: those of the last room are still being looked at, or are evidence

        /// <summary>Measures where one can walk. The looking round goes on by itself afterwards.</summary>
        public IEnumerator Begin(Transform body, Camera view, int spots, Vector3? only, Action<Dictionary<string, object>> done)
        {
            Stop();
            int mine = run;
            Body = body;
            if (only != null)   // one place again, just as it was looked at before
            {
                done(new Dictionary<string, object> { ["spots"] = 1 });
                StartCoroutine(Go(mine, view, new List<Vector3> { only.Value }, 0f));
                yield break;
            }
            var map = new OwlMap(body, view);
            IEnumerator grow = map.Grow();
            while (grow.MoveNext()) { excuse(0.1f); yield return null; if (body == null || view == null || mine != run) { done(null); yield break; } }
            if (map.cells.Count < 6) { done(null); yield break; }
            Map = map;
            measuredAt = Time.realtimeSinceStartup;
            List<Vector3> stops = Stops(map, spots, out int more);
            done(new Dictionary<string, object> { ["cells"] = map.cells.Count, ["spots"] = stops.Count, ["left_out"] = more, ["full"] = map.Full, ["map"] = map.Picture() });
            if (stops.Count > 0) StartCoroutine(Go(mine, view, stops, map.Eye));
        }

        /// <summary>The map as it is now, with the doors that have been opened since. Not more often than every few seconds.</summary>
        public IEnumerator Again(float older = 4f)
        {
            OwlMap map = Map;
            if (map == null || Time.realtimeSinceStartup - measuredAt < older) yield break;
            IEnumerator grow = map.Again();
            while (grow.MoveNext()) { excuse(0.1f); yield return null; if (Map != map || Body == null) yield break; }
            measuredAt = Time.realtimeSinceStartup;
        }

        public void Stop()
        {
            run++;
            Busy = false;
            Map = null;
            if (eye != null) Destroy(eye.gameObject);
            if (page != null) page.Release();
            eye = null;
            page = null;
        }

        private void Update()
        {
            if (Map == null || Body == null || Time.realtimeSinceStartup < walkedAt) return;
            walkedAt = Time.realtimeSinceStartup + 0.25f;
            Map.Walked(Body.position);
        }

        /// <summary>Few enough places to look at, and yet each step of the way lies near one of them.</summary>
        private static List<Vector3> Stops(OwlMap map, int most, out int leftOut)
        {
            var chosen = new List<Vector3>();
            leftOut = 0;
            foreach (OwlMap.Cell c in map.cells)
            {
                if (c.next.Count < 4) continue;   // with the nose at a wall there is little to see
                if (chosen.Any(p => Mathf.Abs(p.y - c.at.y) < 1.5f && (p - c.at).sqrMagnitude < Apart * Apart && map.Clear(p, c.at, out bool door) && !door)) continue;
                if (chosen.Count >= most) { leftOut++; continue; }
                chosen.Add(c.at);
            }
            if (chosen.Count == 0 && most > 0) chosen.Add(map.cells[0].at);
            return chosen;
        }

        private IEnumerator Go(int mine, Camera view, List<Vector3> stops, float height)
        {
            Busy = true;
            round = $"{DateTimeOffset.UtcNow.ToUnixTimeSeconds() % 1000000}";
            eye = Twin(view);
            page = new RenderTexture(Wide, Wide * 9 / 16, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
            eye.targetTexture = page;
            Transform body = Body;
            for (int k = 0; k < stops.Count; k++)
            {
                var files = new List<object>();
                var seen = new List<object>();
                var holds = new List<object>();   // for each picture: where each thing is in it, and whether something holds it
                var odd = new List<(int look, Dictionary<string, object> f)>();
                Vector3 at = stops[k] + Vector3.up * height;
                for (int n = 0; n < Looks; n++)
                {
                    yield return null;
                    yield return null;   // the game needs most of the frames
                    if (mine != run) yield break;
                    if (view == null || body == null || eye == null) { End(mine, k, stops.Count); yield break; }
                    excuse(0.15f);
                    eye.transform.SetPositionAndRotation(at, Quaternion.Euler(4f, 360f / Looks * n, 0f));
                    Draw(body, view);
                    string name = $"ghost-{round}-{k + 1:000}-{n}.jpg";
                    files.Add(name);
                    Save(name);
                    Dictionary<string, object> world = OwlWorld.Check(eye, body, true);
                    seen.Add(((List<object>)world["seen"]).Take(40).Select(s => ((Dictionary<string, object>)s)["name"]).ToList<object>());
                    holds.Add(((List<object>)world["seen"]).Select(s => { var t = (Dictionary<string, object>)s; var r = (float[])t["rect"]; return (object)new[] { r[0], r[1], r[2], r[3], (bool)t["held"] ? 1f : 0f }; }).ToList());
                    foreach (object f in (List<object>)world["findings"]) odd.Add((n, (Dictionary<string, object>)f));
                }
                if (odd.Count > 0)   // what falls, swings or is carried is somewhere else half a second later
                {
                    yield return new WaitForSecondsRealtime(0.5f);
                    var still = new List<(int, Dictionary<string, object>)>();
                    foreach (int n in odd.Select(o => o.look).Distinct().ToList())
                    {
                        yield return null;
                        if (mine != run) yield break;
                        if (view == null || body == null || eye == null) { End(mine, k, stops.Count); yield break; }
                        excuse(0.15f);
                        eye.transform.SetPositionAndRotation(at, Quaternion.Euler(4f, 360f / Looks * n, 0f));
                        var again = new HashSet<string>(((List<object>)OwlWorld.Check(eye, body, true)["findings"]).Select(f => Key((Dictionary<string, object>)f)));
                        still.AddRange(odd.Where(o => o.look == n && again.Contains(Key(o.f))));
                    }
                    odd = still;
                }
                float give = Time.realtimeSinceStartup + 3f;
                while (waiting > 2 && Time.realtimeSinceStartup < give) yield return null;
                if (mine != run) yield break;
                report("spot", new Dictionary<string, object>
                {
                    ["n"] = k + 1, ["of"] = stops.Count, ["at"] = new[] { at.x, at.y, at.z }, ["files"] = files, ["seen"] = seen, ["holds"] = holds,
                    ["findings"] = odd.Select(o => { var f = new Dictionary<string, object>(o.f) { ["look"] = o.look }; return (object)f; }).ToList(),
                });
            }
            End(mine, stops.Count, stops.Count);
        }

        private static string Key(Dictionary<string, object> f) => f["kind"] + "|" + f["object"] + "|" + f["what"];

        private void End(int mine, int done, int of)
        {
            if (mine != run) return;
            Busy = false;
            if (eye != null) Destroy(eye.gameObject);
            report("scanned", new Dictionary<string, object> { ["done"] = done, ["of"] = of });
        }

        /// <summary>The player's own hands and body are not part of the place.</summary>
        private void Draw(Transform body, Camera view)
        {
            var hidden = new List<Renderer>();
            foreach (Renderer r in body.GetComponentsInChildren<Renderer>().Concat(view.GetComponentsInChildren<Renderer>())) if (!r.forceRenderingOff) { r.forceRenderingOff = true; hidden.Add(r); }
            try { eye.Render(); }
            finally { foreach (Renderer r in hidden) r.forceRenderingOff = false; }
        }

        private void Save(string name)
        {
            waiting++;
            int wide = page.width, high = page.height;
            string path = Path.Combine(folder, name);
            AsyncGPUReadback.Request(page, 0, TextureFormat.RGBA32, request =>
            {
                if (request.hasError) { waiting--; return; }
                byte[] pixels = request.GetData<byte>().ToArray();
                System.Threading.Tasks.Task.Run(() =>
                {
                    try { OwlCapture.Write(path, OwlCapture.Encode(pixels, wide, high, true)); } catch (IOException) { } finally { System.Threading.Interlocked.Decrement(ref waiting); }
                });
            });
        }

        /// <summary>A camera that draws as the player's does, with the same effects, and that the game does not know about.</summary>
        private static Camera Twin(Camera view)
        {
            var go = new GameObject("ReproOwl eye") { hideFlags = HideFlags.HideAndDontSave };
            Camera eye = go.AddComponent<Camera>();
            eye.CopyFrom(view);
            eye.enabled = false;
            eye.rect = new Rect(0, 0, 1, 1);
            eye.fieldOfView = Mathf.Clamp(view.fieldOfView, 50f, 70f);
            eye.nearClipPlane = Mathf.Min(view.nearClipPlane, 0.08f);
            foreach (Component extra in view.GetComponents<Component>())
            {
                if (extra == null || !extra.GetType().Name.EndsWith("AdditionalCameraData")) continue;
                Component copy = go.GetComponent(extra.GetType()) ?? go.AddComponent(extra.GetType());
                JsonUtility.FromJsonOverwrite(JsonUtility.ToJson(extra), copy);
                // Cameras stacked on top draw hands and menus, which belong to the player's own eye.
                if (copy.GetType().GetProperty("cameraStack")?.GetValue(copy) is System.Collections.IList stack) stack.Clear();
            }
            return eye;
        }

        private void OnDestroy() => Stop();
    }
}
