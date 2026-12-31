using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Unity.Collections;
using UnityEditor;
using UnityEngine;
using UnityEngine.SceneManagement;
using Object = UnityEngine.Object;

namespace ReproOwl.Editor
{
    /// <summary>
    /// Looks through the project's models and prefabs, and what lies in the open scenes: what is missing, broken or heavier than it needs
    /// to be. Then takes pictures of the models from four sides for the AI to look at. Changes no asset.
    /// </summary>
    public static class OwlModels
    {
        private static bool Phone => EditorUserBuildSettings.activeBuildTarget is BuildTarget.Android or BuildTarget.iOS || PlayerSettings.defaultInterfaceOrientation != UIOrientation.AutoRotation && PlayerSettings.defaultInterfaceOrientation is UIOrientation.Portrait;
        private static int TooMany => Phone ? 30000 : 100000;

        private static string from = "";   // the prefab or scene being looked at: what has to be opened to see the fault again

        /// <param name="folder">Where the pictures go ("" for none).</param>
        /// <param name="only">Asset paths to look at again; null for all.</param>
        public static IEnumerator Scan(string folder, List<string> only, Action<string, (string, object)[]> say)
        {
            var found = new List<object>();
            var unseen = new List<object>();
            var placed = new Dictionary<string, Vector2>();
            var clips = new HashSet<AnimationClip>();
            string[] paths = only?.ToArray() ?? AssetDatabase.FindAssets("t:Model t:Prefab", new[] { "Assets" }).Select(AssetDatabase.GUIDToAssetPath).Distinct()
                .Where(p => p.IndexOf("TextMesh Pro", StringComparison.OrdinalIgnoreCase) < 0 && p.IndexOf("/Editor/", StringComparison.Ordinal) < 0).OrderBy(p => p, StringComparer.Ordinal).ToArray();
            int idle = 0;
            if (only == null && Used() is { } used)
            {
                idle = paths.Length;
                paths = paths.Where(used.Contains).ToArray();
                idle -= paths.Length;
            }
            var meshes = new Dictionary<Mesh, List<object>>();
            var textures = new HashSet<Texture>();
            var pictured = new List<(string path, int triangles, bool trouble)>();
            int models = 0;
            long triangles = 0;
            for (int n = 0; n < paths.Length; n++)
            {
                if (n % 10 == 0) say("scan_progress", new (string, object)[] { ("done", n), ("total", paths.Length), ("at", paths[n]) });
                var root = AssetDatabase.LoadAssetAtPath<GameObject>(paths[n]);
                from = paths[n];
                if (root == null)
                {
                    if (!Enumerable.Range(0, SceneManager.sceneCount).Any(i => SceneManager.GetSceneAt(i) is { isLoaded: true } s && s.path == paths[n])) unseen.Add(paths[n]);
                    continue;
                }
                int before = found.Count, mine = 0;
                Broken(found, root, paths[n], "");
                Moves(found, root, paths[n], clips);
                Lods(found, root, paths[n]);
                foreach (Renderer r in root.GetComponentsInChildren<Renderer>(true))
                {
                    if (!(r is MeshRenderer || r is SkinnedMeshRenderer)) continue;
                    mine += Look(found, r, paths[n], meshes, textures);
                    yield return null;
                }
                if (mine > 0) { models++; triangles += mine; pictured.Add((paths[n], mine, found.Count > before)); Whole(found, root, paths[n], mine); }
                yield return null;
            }
            {
                var known = new HashSet<GameObject>();
                for (int i = 0; i < SceneManager.sceneCount; i++)
                {
                    Scene scene = SceneManager.GetSceneAt(i);
                    if (!scene.isLoaded) continue;
                    from = scene.path;
                    bool wanted = only == null || only.Contains(scene.path);
                    foreach (GameObject root in scene.GetRootGameObjects())
                    {
                        if (wanted) Broken(found, root, scene.path, "scene");
                        foreach (Renderer r in root.GetComponentsInChildren<Renderer>(true))
                        {
                            if (!(r is MeshRenderer || r is SkinnedMeshRenderer)) continue;
                            Sized(placed, known, r);
                            if (!wanted) continue;
                            Placed(found, r, scene.path);
                            yield return null;
                        }
                    }
                }
            }
            // The troubled ones first, then the heaviest: those are the ones worth a look.
            var shots = new List<object>();
            if (folder.Length > 0)
                foreach (var (path, _, _) in pictured.OrderByDescending(p => p.trouble).ThenByDescending(p => p.triangles).Take(24))
                {
                    say("scan_progress", new (string, object)[] { ("done", paths.Length), ("total", paths.Length), ("at", "Chụp " + Path.GetFileName(path)) });
                    string name = "model-" + shots.Count.ToString("00");
                    if (Picture(path, Path.Combine(folder, name), out Vector3 size, out List<object> loose))
                        shots.Add(new Dictionary<string, object> { ["asset"] = path, ["file"] = name + "-1.jpg", ["views"] = Enumerable.Range(1, 4).Select(i => (object)(name + "-" + i + ".jpg")).ToList(),
                            ["size"] = new List<object> { size.x, size.y, size.z }, ["placed"] = placed.TryGetValue(path, out Vector2 by) ? new List<object> { by.x, by.y } : null, ["loose"] = loose });
                    yield return null;
                }
            say("scan_done", new (string, object)[] { ("findings", found), ("shots", shots), ("models", models), ("triangles", triangles), ("looked", paths.Length), ("limit", TooMany), ("unseen", unseen), ("idle", idle) });
        }

        /// <summary>What ends up in the game: everything its scenes and Resources lead to. Old versions lying about are nobody's problem. Null: it cannot be told from here.</summary>
        private static HashSet<string> Used()
        {
            string[] scenes = EditorBuildSettings.scenes.Where(s => s.enabled && File.Exists(s.path)).Select(s => s.path).ToArray();
            if (scenes.Length == 0 || AssetDatabase.IsValidFolder("Assets/AddressableAssetsData") || AssetDatabase.GetAllAssetBundleNames().Length > 0) return null;
            var roots = new List<string>(scenes);
            for (int i = 0; i < SceneManager.sceneCount; i++) if (SceneManager.GetSceneAt(i).path is { Length: > 0 } open) roots.Add(open);
            roots.AddRange(AssetDatabase.GetAllAssetPaths().Where(p => p.StartsWith("Assets/") && p.Contains("/Resources/") && !p.Contains("/Editor/") && !AssetDatabase.IsValidFolder(p)));
            return new HashSet<string>(AssetDatabase.GetDependencies(roots.Distinct().ToArray(), true));
        }

        private static void Add(List<object> found, string kind, string asset, Transform t, string what, string severity)
        {
            if (found.Count >= 400) return;
            found.Add(new Dictionary<string, object> { ["kind"] = kind, ["asset"] = asset, ["object"] = t == null ? "" : OwlLayout.Path(t), ["what"] = what, ["severity"] = severity, ["from"] = from });
        }

        // ------------------------------------------------------------------ references

        private static void Broken(List<object> found, GameObject root, string asset, string where)
        {
            foreach (Transform t in root.GetComponentsInChildren<Transform>(true))
            {
                // Inside a prefab placed in a scene, the prefab itself is told about it once.
                if (where == "scene" && PrefabUtility.IsPartOfPrefabInstance(t.gameObject)) continue;
                int lost = GameObjectUtility.GetMonoBehavioursWithMissingScriptCount(t.gameObject);
                if (lost > 0) Add(found, "script", asset, t, $"{lost} script bị mất", "P1");
                foreach (Component c in t.GetComponents<Component>())
                {
                    if (c == null || c is Transform) continue;
                    using (var o = new SerializedObject(c))
                    {
                        SerializedProperty p = o.GetIterator();
                        while (p.NextVisible(true))
                            if (p.propertyType == SerializedPropertyType.ObjectReference && p.objectReferenceValue == null && p.objectReferenceInstanceIDValue != 0)
                                Add(found, "reference", asset, t, $"{c.GetType().Name}.{p.propertyPath} trỏ tới thứ đã bị xóa", "P2");
                    }
                }
            }
        }

        // ------------------------------------------------------------------ one renderer

        private static Mesh MeshOf(Renderer r) => r is SkinnedMeshRenderer s ? s.sharedMesh : r.TryGetComponent(out MeshFilter f) ? f.sharedMesh : null;

        private static int Look(List<object> found, Renderer r, string asset, Dictionary<Mesh, List<object>> known, HashSet<Texture> textures)
        {
            Mesh mesh = MeshOf(r);
            if (mesh == null)
            {
                if (r.GetComponent("TextMeshPro") == null && r.GetComponent<TextMesh>() == null && r.enabled && !Built(r)) Add(found, "mesh", asset, r.transform, "không có lưới", "P2");
                return 0;
            }
            Materials(found, r, mesh, asset, textures);
            if (r is SkinnedMeshRenderer s && s.bones.Count(b => b == null) is var lost && lost > 0) Add(found, "bones", asset, r.transform, $"mất {lost}/{s.bones.Length} xương, chỗ gắn vào xương đó sẽ méo", "P1");
            int triangles = Triangles(mesh);
            if (!known.ContainsKey(mesh)) { known[mesh] = null; Geometry(found, r, mesh, asset); }
            return triangles;
        }

        private static int Triangles(Mesh mesh)
        {
            int n = 0;
            for (int i = 0; i < mesh.subMeshCount; i++) if (mesh.GetTopology(i) == MeshTopology.Triangles) n += (int)(mesh.GetIndexCount(i) / 3);
            return n;
        }

        /// <summary>A mesh that a script on the same object makes when the game runs is not missing.</summary>
        private static bool Built(Renderer r) => r.GetComponentsInParent<MonoBehaviour>(true).Any(b => b != null);

        private static void Materials(List<object> found, Renderer r, Mesh mesh, string asset, HashSet<Texture> textures)
        {
            Material[] all = r.sharedMaterials;
            if (all.Length == 0 || all.All(m => m == null)) { if (r.enabled && !Built(r)) Add(found, "material", asset, r.transform, "không có vật liệu, sẽ hiện màu hồng", "P1"); return; }
            if (all.Any(m => m == null)) Add(found, "material", asset, r.transform, $"thiếu vật liệu ở {all.Count(m => m == null)}/{all.Length} phần", "P1");
            else if (all.Length < mesh.subMeshCount) Add(found, "material", asset, r.transform, $"{mesh.subMeshCount} phần nhưng chỉ có {all.Length} vật liệu, phần thừa không hiện", "P1");
            foreach (Material m in all)
            {
                if (m == null) continue;
                if (m.shader == null || m.shader.name == "Hidden/InternalErrorShader" || ShaderUtil.ShaderHasError(m.shader)) Add(found, "shader", asset, r.transform, $"vật liệu {m.name} hỏng shader, sẽ hiện màu hồng", "P1");
                else if (UnityEngine.Rendering.GraphicsSettings.currentRenderPipeline != null && (m.shader.name == "Standard" || m.shader.name.StartsWith("Legacy Shaders/"))) Add(found, "shader", asset, r.transform, $"vật liệu {m.name} dùng shader {m.shader.name}, không hợp với URP/HDRP", "P1");
                foreach (string p in m.GetTexturePropertyNames())
                {
                    Texture t = m.GetTexture(p);
                    if (t == null || !textures.Add(t)) continue;
                    string path = AssetDatabase.GetAssetPath(t);
                    int most = Phone ? 2048 : 4096;
                    if (path.StartsWith("Assets/") && Mathf.Max(t.width, t.height) > most) Add(found, "texture", path, null, $"{t.width} x {t.height}, lớn hơn {most} ({UnityEngine.Profiling.Profiler.GetRuntimeMemorySizeLong(t) >> 20} MB)", "P3");
                    if (path.StartsWith("Assets/") && AssetImporter.GetAtPath(path) is TextureImporter { isReadable: true }) Add(found, "texture", path, null, "bật Read/Write nên tốn gấp đôi bộ nhớ", "P3");
                }
            }
        }

        private static void Geometry(List<object> found, Renderer r, Mesh mesh, string asset)
        {
            Transform t = r.transform;
            string where = AssetDatabase.GetAssetPath(mesh);
            if (!where.StartsWith("Assets/")) return;   // Unity's own cube is Unity's business
            asset = where;
            using (Mesh.MeshDataArray data = MeshUtility.AcquireReadOnlyMeshData(mesh))
            {
                Mesh.MeshData d = data[0];
                int count = d.vertexCount;
                if (count == 0) { Add(found, "mesh", asset, t, $"lưới {mesh.name} rỗng", "P1"); return; }
                using (var v = new NativeArray<Vector3>(count, Allocator.Temp))
                using (var normals = new NativeArray<Vector3>(count, Allocator.Temp))
                {
                    d.GetVertices(v);
                    bool lit = d.HasVertexAttribute(UnityEngine.Rendering.VertexAttribute.Normal);
                    if (lit) d.GetNormals(normals);
                    else Add(found, "normals", asset, t, $"lưới {mesh.name} không có normal, ánh sáng sẽ sai", "P2");
                    bool textured = r.sharedMaterials.Any(m => m != null && m.mainTexture != null);
                    if (textured && !d.HasVertexAttribute(UnityEngine.Rendering.VertexAttribute.TexCoord0)) Add(found, "uv", asset, t, $"lưới {mesh.name} không có UV nhưng vật liệu có ảnh", "P2");
                    for (int i = 0; i < count; i++) if (!float.IsFinite(v[i].x + v[i].y + v[i].z)) { Add(found, "mesh", asset, t, $"lưới {mesh.name} có đỉnh không hợp lệ (NaN)", "P1"); return; }
                    long flat = 0, wrong = 0, all = 0;
                    double turned = 0, area = 0;   // by surface: slivers along a rounded edge often lean the other way and nobody sees them
                    for (int s = 0; s < d.subMeshCount; s++)
                    {
                        UnityEngine.Rendering.SubMeshDescriptor part = d.GetSubMesh(s);
                        if (part.topology != MeshTopology.Triangles || part.indexCount == 0) continue;
                        Material skin = r.sharedMaterials.Length > 0 ? r.sharedMaterials[Mathf.Min(s, r.sharedMaterials.Length - 1)] : null;
                        bool both = skin != null && (skin.HasProperty("_Cull") && skin.GetFloat("_Cull") == 0 || skin.doubleSidedGI);   // leaves and cloth: drawn from both sides, lit as the artist wanted
                        using (var index = new NativeArray<int>(part.indexCount, Allocator.Temp))
                        {
                            d.GetIndices(index, s);
                            for (int i = 0; i + 2 < index.Length; i += 3)
                            {
                                Vector3 a = v[index[i]], ab = v[index[i + 1]] - a, ac = v[index[i + 2]] - a, cross = Vector3.Cross(ab, ac);
                                float longest = Mathf.Max(ab.sqrMagnitude, Mathf.Max(ac.sqrMagnitude, (ab - ac).sqrMagnitude));
                                all++;
                                if (longest == 0 || cross.sqrMagnitude < 1e-10f * longest * longest) { flat++; continue; }   // against its own size: letters on a key are small, not flat
                                area += cross.magnitude;
                                if (lit && !both && Vector3.Dot(cross, normals[index[i]] + normals[index[i + 1]] + normals[index[i + 2]]) < 0) { wrong++; turned += cross.magnitude; }
                            }
                        }
                    }
                    if (all == 0) return;
                    if (flat > 20 && flat * 100 > all * 2) Add(found, "mesh", asset, t, $"lưới {mesh.name}: {flat} tam giác dẹt ({100f * flat / all:0.#}%)", "P3");
                    if (wrong > 10 && turned > area * 0.03) Add(found, "normals", asset, t, $"lưới {mesh.name}: {100 * turned / area:0}% bề mặt có normal ngược chiều, dễ bị tối hoặc nhìn xuyên", "P2");
                }
            }
        }

        private static void Whole(List<object> found, GameObject root, string asset, int triangles)
        {
            // A prefab that only holds a model repeats what was said about the model.
            if (triangles > TooMany && PrefabUtility.GetPrefabAssetType(root) is PrefabAssetType.Model or PrefabAssetType.Regular && root.GetComponentInChildren<LODGroup>(true) == null && (asset.EndsWith(".prefab") == false || !FromOneModel(root)))
                Add(found, "heavy", asset, root.transform, $"{triangles:N0} tam giác, chưa có LOD (mức khuyên dùng dưới {TooMany:N0})", "P3");
            foreach (MeshCollider c in root.GetComponentsInChildren<MeshCollider>(true))
                if (c.sharedMesh != null && !c.convex && c.sharedMesh.triangles.Length / 3 is var n && n > 5000) Add(found, "collider", asset, c.transform, $"MeshCollider {n:N0} tam giác, nên dùng khối đơn giản", "P3");
        }

        private static bool FromOneModel(GameObject root) => root.GetComponentsInChildren<Transform>(true).Any(t => PrefabUtility.GetCorrespondingObjectFromSource(t.gameObject) is { } s && PrefabUtility.GetPrefabAssetType(s) == PrefabAssetType.Model);

        // ------------------------------------------------------------------ how it moves

        private static void Moves(List<object> found, GameObject root, string asset, HashSet<AnimationClip> known)
        {
            foreach (Animator a in root.GetComponentsInChildren<Animator>(true))
            {
                if (a.runtimeAnimatorController == null) continue;
                foreach (AnimationClip clip in a.runtimeAnimatorController.animationClips.Where(c => c != null).Distinct())
                {
                    EditorCurveBinding[] all = AnimationUtility.GetCurveBindings(clip);
                    if (!clip.isHumanMotion && a.hasTransformHierarchy)
                    {
                        string[] paths = all.Where(b => b.type == typeof(Transform) && b.path.Length > 0).Select(b => b.path).Distinct().ToArray(), lost = paths.Where(p => a.transform.Find(p) == null).ToArray();
                        // One helper bone that only its own library knows moves nothing anybody sees.
                        if (lost.Length * 10 >= paths.Length && lost.Length > 0) Add(found, "clip", asset, a.transform, $"động tác {clip.name} điều khiển {lost.Length}/{paths.Length} bộ phận không có trong model, ví dụ {lost[0].Split('/').Last()}", lost.Length * 2 > paths.Length ? "P2" : "P3");
                    }
                    if (!known.Add(clip) || clip.length < 0.2f) continue;
                    AnimationClipSettings how = AnimationUtility.GetAnimationClipSettings(clip);
                    if (how.loopTime && !how.loopBlend && Loop(clip, all) is { } gap) Add(found, "loop", AssetDatabase.GetAssetPath(clip), null, $"động tác {clip.name} lặp lại nhưng cuối và đầu không khớp: {gap}", "P3");
                }
            }
        }

        /// <summary>The part whose last pose is furthest from its first, when that is far more than it ever moves from one frame to the next.</summary>
        private static string Loop(AnimationClip clip, EditorCurveBinding[] all)
        {
            int steps = Mathf.Clamp(Mathf.RoundToInt(clip.length * 30), 6, 300);
            float worst = 0;
            string said = null;
            void Weigh(string part, float least, Func<float, float, float> apart, string unit)
            {
                float most = 0, gap = apart(0, clip.length);
                for (int i = 0; i < steps; i++) most = Mathf.Max(most, apart(clip.length * i / steps, clip.length * (i + 1) / steps));
                if (gap < least || gap < most * 3 || gap / least <= worst) return;
                worst = gap / least;
                said = $"{part.Split('/').Last()} lệch {gap:0.#}{unit}";
            }
            foreach (var part in all.Where(b => b.type == typeof(Transform) && b.path.Length > 0 && b.propertyName.StartsWith("m_LocalRotation.")).GroupBy(b => b.path))
            {
                AnimationCurve[] c = "xyzw".Select(k => part.Where(b => b.propertyName.EndsWith("." + k)).Select(b => AnimationUtility.GetEditorCurve(clip, b)).FirstOrDefault()).ToArray();
                if (c.Any(k => k == null)) continue;
                Quaternion At(float t) => new Quaternion(c[0].Evaluate(t), c[1].Evaluate(t), c[2].Evaluate(t), c[3].Evaluate(t)).normalized;
                Weigh(part.Key, 25, (s, t) => Quaternion.Angle(At(s), At(t)), " độ");
            }
            foreach (EditorCurveBinding b in all)
            {
                bool euler = b.type == typeof(Transform) && b.path.Length > 0 && b.propertyName.StartsWith("localEulerAngles"), muscle = b.type == typeof(Animator) && HumanTrait.MuscleName.Contains(b.propertyName);
                if (!euler && !muscle) continue;
                AnimationCurve c = AnimationUtility.GetEditorCurve(clip, b);
                if (euler) Weigh(b.path, 25, (s, t) => Mathf.Abs(Mathf.DeltaAngle(c.Evaluate(s), c.Evaluate(t))), " độ");
                else Weigh(b.propertyName, 0.35f, (s, t) => Mathf.Abs(c.Evaluate(s) - c.Evaluate(t)), " (mức cơ)");
            }
            return said;
        }

        // ------------------------------------------------------------------ simpler versions for far away

        private static void Lods(List<object> found, GameObject root, string asset)
        {
            foreach (LODGroup g in root.GetComponentsInChildren<LODGroup>(true))
            {
                LOD[] all = g.GetLODs();
                int before = 0;
                float whole = 0;
                for (int i = 0; i < all.Length; i++)
                {
                    Renderer[] some = (all[i].renderers ?? Array.Empty<Renderer>()).Where(r => r != null).ToArray();
                    if (some.Length == 0) { Add(found, "lod", asset, g.transform, $"LOD {i} trống, tới khoảng cách đó vật biến mất", "P2"); continue; }
                    if (some.Any(r => !(r is MeshRenderer || r is SkinnedMeshRenderer))) continue;   // a flat picture for far away is judged by nobody's triangles
                    int now = some.Sum(r => MeshOf(r) is { } m ? Triangles(m) : 0);
                    Bounds b = some[0].bounds;
                    foreach (Renderer r in some) b.Encapsulate(r.bounds);
                    float size = b.size.magnitude;
                    if (before > 0 && now > before * 1.05f) Add(found, "lod", asset, g.transform, $"LOD {i} nặng hơn LOD {i - 1} ({now:N0} so với {before:N0} tam giác)", "P3");
                    if (whole > 0 && Mathf.Abs(size - whole) > whole * 0.2f) Add(found, "lod", asset, g.transform, $"LOD {i} to nhỏ khác LOD 0 {Mathf.Abs(size - whole) / whole:P0}, sẽ thấy vật nhảy cỡ khi đi xa", "P3");
                    before = now;
                    if (whole == 0) whole = size;
                }
            }
        }

        // ------------------------------------------------------------------ as placed in a scene

        /// <summary>How many times its own size each prefab and model is placed in the open scenes, from the smallest to the largest.</summary>
        private static void Sized(Dictionary<string, Vector2> placed, HashSet<GameObject> known, Renderer r)
        {
            foreach (GameObject whole in new[] { PrefabUtility.GetNearestPrefabInstanceRoot(r.gameObject), PrefabUtility.GetOutermostPrefabInstanceRoot(r.gameObject) })
            {
                if (whole == null || !known.Add(whole)) continue;
                string path = PrefabUtility.GetPrefabAssetPathOfNearestInstanceRoot(whole);
                var asset = AssetDatabase.LoadAssetAtPath<GameObject>(path);
                if (asset == null) continue;
                Vector3 a = whole.transform.lossyScale, b = asset.transform.localScale;
                float by = Mathf.Pow(Mathf.Abs(a.x * a.y * a.z) / Mathf.Max(1e-12f, Mathf.Abs(b.x * b.y * b.z)), 1f / 3);
                if (by > 0 && float.IsFinite(by)) placed[path] = placed.TryGetValue(path, out Vector2 had) ? new Vector2(Mathf.Min(had.x, by), Mathf.Max(had.y, by)) : new Vector2(by, by);
            }
        }

        private static void Placed(List<object> found, Renderer r, string scene)
        {
            Mesh mesh = MeshOf(r);
            if (mesh == null || !r.enabled || !r.gameObject.activeInHierarchy) return;
            Vector3 s = r.transform.lossyScale;
            if (s.x * s.y * s.z < 0 && r.TryGetComponent(out Collider _)) Add(found, "scale", scene, r.transform, $"bị lật (scale {s.x:0.##}, {s.y:0.##}, {s.z:0.##}), collider có thể sai", "P3");
            if (Mathf.Abs(s.x) < 1e-5f || Mathf.Abs(s.y) < 1e-5f || Mathf.Abs(s.z) < 1e-5f) Add(found, "scale", scene, r.transform, "scale bằng 0 nên không nhìn thấy", "P2");
            if (r.bounds.center.magnitude > 20000) Add(found, "scale", scene, r.transform, $"nằm cách gốc {r.bounds.center.magnitude:N0} m, hình sẽ rung", "P2");
            if (r.sharedMaterials.Any(m => m == null) && PrefabUtility.IsPartOfPrefabInstance(r.gameObject) == false && !Built(r)) Add(found, "material", scene, r.transform, "thiếu vật liệu trong scene", "P1");
        }

        // ------------------------------------------------------------------ pictures

        /// <summary>The corners of every triangle as it stands, for `OwlLoose`. Of parts that differ by distance only the nearest version counts.</summary>
        private static float[] Corners(Renderer[] parts)
        {
            var far = new HashSet<Renderer>(parts.Select(r => r.GetComponentInParent<LODGroup>()).Where(g => g != null).Distinct().SelectMany(g => g.GetLODs().Skip(1)).SelectMany(l => l.renderers));
            var all = new List<float>();
            foreach (Renderer r in parts.Where(r => !far.Contains(r)))
            {
                Mesh mesh = MeshOf(r), own = null;
                if (mesh == null) continue;
                Matrix4x4 at = r.transform.localToWorldMatrix;
                if (r is SkinnedMeshRenderer s) { mesh = own = new Mesh(); s.BakeMesh(own, true); }
                using (Mesh.MeshDataArray data = MeshUtility.AcquireReadOnlyMeshData(mesh))
                using (var v = new NativeArray<Vector3>(data[0].vertexCount, Allocator.Temp))
                {
                    data[0].GetVertices(v);
                    for (int m = 0; m < data[0].subMeshCount; m++)
                    {
                        UnityEngine.Rendering.SubMeshDescriptor part = data[0].GetSubMesh(m);
                        if (part.topology != MeshTopology.Triangles || part.indexCount == 0) continue;
                        using (var index = new NativeArray<int>(part.indexCount, Allocator.Temp))
                        {
                            data[0].GetIndices(index, m);
                            for (int i = 0; i < index.Length / 3 * 3; i++) { Vector3 p = at.MultiplyPoint3x4(v[index[i]]); all.Add(p.x); all.Add(p.y); all.Add(p.z); }
                        }
                    }
                }
                if (own != null) Object.DestroyImmediate(own);
            }
            return all.ToArray();
        }

        /// <summary>Front, side, back and above, each a picture of its own, and how large it is in metres.</summary>
        private static bool Picture(string path, string file, out Vector3 metres, out List<object> loose)
        {
            const int Side = 768;
            metres = default;
            loose = new List<object>();
            var asset = AssetDatabase.LoadAssetAtPath<GameObject>(path);
            var stage = new PreviewRenderUtility();
            GameObject copy = null;
            try
            {
                copy = (GameObject)Object.Instantiate((Object)asset);
                foreach (MonoBehaviour b in copy.GetComponentsInChildren<MonoBehaviour>(true)) if (b != null) b.enabled = false;
                copy.transform.position = Vector3.zero;   // its own turn stays: many models lie down without it
                stage.AddSingleGO(copy);
                Renderer[] parts = copy.GetComponentsInChildren<Renderer>().Where(r => (r is MeshRenderer || r is SkinnedMeshRenderer) && r.enabled).ToArray();
                if (parts.Length == 0) return false;
                Bounds b0 = parts[0].bounds;
                foreach (Renderer r in parts) b0.Encapsulate(r.bounds);
                float[] corners = Corners(parts);
                if (corners.Length >= 9 && parts.Any(r => r is SkinnedMeshRenderer))   // the box Unity keeps around a body leaves room for every pose
                {
                    b0 = new Bounds(new Vector3(corners[0], corners[1], corners[2]), Vector3.zero);
                    for (int i = 3; i < corners.Length; i += 3) b0.Encapsulate(new Vector3(corners[i], corners[i + 1], corners[i + 2]));
                }
                float size = b0.extents.magnitude;
                if (size < 1e-4f || !float.IsFinite(size)) return false;
                stage.camera.fieldOfView = 30;
                stage.camera.nearClipPlane = size * 0.05f;
                stage.camera.farClipPlane = size * 20f;
                stage.camera.clearFlags = CameraClearFlags.SolidColor;
                stage.camera.backgroundColor = new Color(0.42f, 0.44f, 0.46f);
                stage.lights[0].intensity = 1.3f;
                stage.lights[1].intensity = 0.5f;
                foreach (Light l in stage.lights) l.shadows = LightShadows.None;   // a shadow on the thing looks like a piece cut out of it
                stage.ambientColor = new Color(0.35f, 0.35f, 0.35f);
                metres = b0.size;
                loose = OwlLoose.Find(corners).Take(6).Select(q => (object)new List<object> { q.x, q.y, q.z, q.size, q.share }).ToList();
                var views = new[] { Quaternion.Euler(12, 180, 0), Quaternion.Euler(12, 90, 0), Quaternion.Euler(12, 0, 0), Quaternion.Euler(75, 180, 0) };
                for (int i = 0; i < 4; i++)
                {
                    stage.BeginStaticPreview(new Rect(0, 0, Side, Side));
                    stage.camera.transform.rotation = views[i];
                    stage.lights[0].transform.rotation = views[i] * Quaternion.Euler(18, -22, 0);   // from behind the camera: light from the side makes an edge flare up in the colour of the backdrop
                    stage.lights[1].transform.rotation = views[i] * Quaternion.Euler(-15, 40, 0);
                    stage.camera.transform.position = b0.center - views[i] * Vector3.forward * (size / Mathf.Sin(15 * Mathf.Deg2Rad) * 1.02f);
                    stage.Render(true, true);
                    Texture2D one = stage.EndStaticPreview();
                    File.WriteAllBytes(file + "-" + (i + 1) + ".jpg", one.EncodeToJPG(90));
                    Object.DestroyImmediate(one);
                }
                return true;
            }
            catch (Exception e) { Debug.LogWarning("ReproOwl: không chụp được " + path + ": " + e.Message); return false; }
            finally
            {
                if (copy != null) Object.DestroyImmediate(copy);
                stage.Cleanup();
            }
        }
    }
}
