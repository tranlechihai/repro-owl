using System;
using System.Collections.Generic;
using System.Linq;
using UnityEditor.Profiling;
using UnityEditorInternal;
using UnityEngine.Profiling;

namespace ReproOwl.Editor
{
    /// <summary>Asks Unity's profiler which calls made a frame slow, and which leave garbage.</summary>
    public static class OwlProfiler
    {
        private static readonly string[] idle = { "EditorLoop", "Profiler.", "GC.Alloc", "Semaphore.WaitForSignal", "WaitForTargetFPS", "WaitForLastPresentation", "Gfx.WaitFor", "TimeUpdate.WaitFor", "WaitFor" };

        public static void On()
        {
            ProfilerDriver.profileEditor = false;
            Profiler.enabled = ProfilerDriver.enabled = true;
        }

        public static void Off(bool was)
        {
            if (ProfilerDriver.enabled == was) return;
            Profiler.enabled = ProfilerDriver.enabled = was;
            if (!was) ProfilerDriver.ClearAllFrames();   // recorded frames are held in memory
        }

        private static HierarchyFrameDataView View(int frame) => ProfilerDriver.GetHierarchyFrameDataView(frame, 0, HierarchyFrameDataView.ViewModes.MergeSamplesWithTheSameName, HierarchyFrameDataView.columnDontSort, false);

        // Pictures for the service are read back from the graphics card, so those calls are this agent's too.
        private static bool Ours(string name) => name.IndexOf("ReproOwl", StringComparison.Ordinal) >= 0 || name.IndexOf("AsyncGPUReadback", StringComparison.Ordinal) >= 0 || name.IndexOf("AsyncReadback", StringComparison.Ordinal) >= 0;
        private static int looks;

        /// <summary>The slowest of the last few frames: which one is meant is not certain by the time anyone asks.</summary>
        public static (List<object> calls, float ours) Heavy()
        {
            var result = new List<object>();
            float ours = 0, longest = 0;
            int last = ProfilerDriver.lastFrameIndex, frame = -1;
            for (int f = last; f > last - 4 && f >= ProfilerDriver.firstFrameIndex && f >= 0; f--)
                using (HierarchyFrameDataView v = View(f))
                    if (v != null && v.valid && v.frameTimeMs > longest) { longest = v.frameTimeMs; frame = f; }
            if (frame < 0) return (result, 0);
            using (HierarchyFrameDataView view = View(frame))
            {
                var all = new List<(string name, string path, float self, float total)>();
                var next = new Stack<int>();
                var children = new List<int>();
                next.Push(view.GetRootItemID());
                while (next.Count > 0 && all.Count < 4000)
                {
                    int item = next.Pop();
                    string name = view.GetItemName(item);
                    float total = view.GetItemColumnDataAsFloat(item, HierarchyFrameDataView.columnTotalTime);
                    // This agent's own work, and time spent waiting for the screen or for the Editor, say nothing about the game.
                    if (Ours(name) || idle.Any(o => name.StartsWith(o, StringComparison.Ordinal))) { ours += total; continue; }
                    if (view.GetItemDepth(item) > 0) all.Add((name, view.GetItemPath(item), view.GetItemColumnDataAsFloat(item, HierarchyFrameDataView.columnSelfTime), total));
                    view.GetItemChildren(item, children);
                    foreach (int c in children) next.Push(c);
                }
                foreach (var a in all.OrderByDescending(a => a.self).Take(6).Where(a => a.self > 1f))
                    result.Add(new Dictionary<string, object> { ["name"] = a.name, ["path"] = a.path, ["ms"] = Math.Round(a.self, 1), ["total_ms"] = Math.Round(a.total, 1) });
            }
            return (result, ours);
        }

        /// <summary>Adds each call's own garbage of the last frame to the sums.</summary>
        public static void Garbage(Dictionary<string, double> sums)
        {
            if (ProfilerDriver.lastFrameIndex < 0) return;
            if (++looks % 20 == 0) { ProfilerDriver.ClearAllFrames(); return; }   // a long session must not fill the memory with old frames
            using (HierarchyFrameDataView view = View(ProfilerDriver.lastFrameIndex))
            {
                if (view == null || !view.valid) return;
                var next = new Stack<int>();
                var children = new List<int>();
                next.Push(view.GetRootItemID());
                while (next.Count > 0)
                {
                    int item = next.Pop();
                    float left = view.GetItemColumnDataAsFloat(item, HierarchyFrameDataView.columnGcMemory);
                    if (left <= 0) continue;   // nothing below it either
                    view.GetItemChildren(item, children);
                    foreach (int c in children)
                    {
                        string name = view.GetItemName(c);
                        if (name == "GC.Alloc") continue;
                        left -= view.GetItemColumnDataAsFloat(c, HierarchyFrameDataView.columnGcMemory);
                        if (!Ours(name) && !name.StartsWith("EditorLoop", StringComparison.Ordinal)) next.Push(c);
                    }
                    if (left < 1 || view.GetItemDepth(item) <= 0) continue;
                    string path = view.GetItemPath(item);
                    sums.TryGetValue(path, out double before);
                    sums[path] = before + left;
                }
            }
        }
    }
}
