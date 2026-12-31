using System;
using System.Collections.Generic;
using Unity.Profiling;
using UnityEngine;

namespace ReproOwl
{
    /// <summary>Counts what each frame costs. Frame time in the Editor holds the Editor's own work too, so the game's share is measured apart.</summary>
    public sealed class OwlPerf : IDisposable
    {
        private readonly Dictionary<string, ProfilerRecorder> counters = new Dictionary<string, ProfilerRecorder>();
        private readonly Dictionary<string, double> sum = new Dictionary<string, double>(), top = new Dictionary<string, double>();
        private readonly List<float> frames = new List<float>(1024), game = new List<float>(1024);
        private readonly List<object> slow = new List<object>();
        private ProfilerRecorder loop;
        private int counted, gcBefore, slowTotal;
        private readonly Dictionary<string, double> garbage = new Dictionary<string, double>();
        private int garbageLooks;
        private float quietUntil, garbageAt;
        public float SlowAbove = 50f;

        public OwlPerf()
        {
            gcBefore = GC.CollectionCount(0);
            loop = ProfilerRecorder.StartNew(ProfilerCategory.Internal, "PlayerLoop", 1);
            Count("gc_bytes", ProfilerCategory.Memory, "GC Allocated In Frame");
            Count("draw_calls", ProfilerCategory.Render, "Draw Calls Count");
            Count("batches", ProfilerCategory.Render, "Batches Count");
            Count("set_pass", ProfilerCategory.Render, "SetPass Calls Count");
            Count("triangles", ProfilerCategory.Render, "Triangles Count");
            Count("vertices", ProfilerCategory.Render, "Vertices Count");
            Count("texture_bytes", ProfilerCategory.Memory, "Texture Memory");
            Count("mesh_bytes", ProfilerCategory.Memory, "Mesh Memory");
        }

        private void Count(string name, ProfilerCategory category, string counter)
        {
            ProfilerRecorder r = ProfilerRecorder.StartNew(category, counter, 1);
            if (r.Valid) counters[name] = r; else r.Dispose();
        }

        /// <summary>A picture taken, a phone swapped: our doing, not the game's.</summary>
        public void Excuse(float seconds) => quietUntil = Mathf.Max(quietUntil, Time.realtimeSinceStartup + seconds);

        public void Tick()
        {
            if (Time.realtimeSinceStartup < quietUntil) return;
            float whole = Time.unscaledDeltaTime * 1000f, own = loop.Valid && loop.LastValue > 0 ? loop.LastValue / 1e6f : whole;
            frames.Add(whole);
            game.Add(own);
            counted++;
            foreach (var pair in counters)
            {
                double v = pair.Value.LastValue;
                sum.TryGetValue(pair.Key, out double s);
                sum[pair.Key] = s + v;
                top.TryGetValue(pair.Key, out double t);
                if (v > t) top[pair.Key] = v;
            }
            if (OwlHooks.Garbage != null && Time.realtimeSinceStartup > garbageAt)
            {
                garbageAt = Time.realtimeSinceStartup + 0.7f;
                garbageLooks++;
                OwlHooks.Garbage(garbage);
                Excuse(0.1f);   // reading the profiler is slow itself
            }
            if (own < SlowAbove) return;
            if (slow.Count >= 5) { slowTotal++; return; }
            List<object> calls = null;
            if (OwlHooks.HeavyCalls != null)
            {
                float ours;
                (calls, ours) = OwlHooks.HeavyCalls();
                Excuse(0.25f);
                if (own - ours < SlowAbove) return;
            }
            slowTotal++;
            slow.Add(new Dictionary<string, object> { ["frame"] = Time.frameCount - 1, ["ms"] = own, ["calls"] = calls });
        }

        private static float At(List<float> sorted, float q) => sorted[Mathf.Min(sorted.Count - 1, (int)(q * sorted.Count))];

        public Dictionary<string, object> Take()
        {
            if (frames.Count < 10) return null;
            frames.Sort();
            game.Sort();
            var body = new Dictionary<string, object>
            {
                ["frames"] = frames.Count, ["p50"] = At(frames, .5f), ["p95"] = At(frames, .95f), ["p99"] = At(frames, .99f), ["max"] = frames[frames.Count - 1],
                ["game_p50"] = At(game, .5f), ["game_p95"] = At(game, .95f), ["game_max"] = game[game.Count - 1], ["slow"] = new List<object>(slow), ["slow_total"] = slowTotal,
                ["gc"] = GC.CollectionCount(0) - gcBefore, ["memory_mb"] = UnityEngine.Profiling.Profiler.GetTotalAllocatedMemoryLong() / 1048576f,
            };
            foreach (var pair in sum) body[pair.Key] = Math.Round(pair.Value / Math.Max(1, counted));
            foreach (var pair in top) body[pair.Key + "_max"] = pair.Value;
            if (garbageLooks > 0)
            {
                var worst = new List<KeyValuePair<string, double>>(garbage);
                worst.Sort((a, b) => b.Value.CompareTo(a.Value));
                double all = 0;
                var most = new List<object>();
                foreach (var pair in worst)
                {
                    all += pair.Value;
                    if (most.Count < 5) most.Add(new Dictionary<string, object> { ["path"] = pair.Key, ["bytes"] = Math.Round(pair.Value / garbageLooks) });
                }
                body["garbage"] = most;
                body["garbage_bytes"] = Math.Round(all / garbageLooks);
                garbage.Clear();
                garbageLooks = 0;
            }
            frames.Clear(); game.Clear(); slow.Clear(); sum.Clear(); top.Clear();
            counted = slowTotal = 0;
            gcBefore = GC.CollectionCount(0);
            return body;
        }

        public void Dispose()
        {
            loop.Dispose();
            foreach (ProfilerRecorder r in counters.Values) r.Dispose();
        }
    }
}
