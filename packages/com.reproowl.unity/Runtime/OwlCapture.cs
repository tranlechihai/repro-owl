using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using Unity.Collections;
using UnityEngine;
using UnityEngine.Rendering;

namespace ReproOwl
{
    /// <summary>
    /// Pictures of what the camera and the UI drew: named shots, a small live picture, and a watch for something that changes for
    /// one to three frames and comes back. Files go only into the folder the runner gave.
    /// </summary>
    public sealed class OwlCapture : MonoBehaviour
    {
        private const int WatchWidth = 96, WatchHeight = 54, KeepLong = 480, LiveLong = 1120, Ring = 44, StripBefore = 24, StripAfter = 8, MostStrips = 40;
        private int KeepWidth, KeepHeight;

        private sealed class Kept { public int frame; public double at; public byte[] gray; public byte[] rgba; public int writing; }
        private sealed class Wanted { public string name; public int frame; }
        private readonly List<Wanted> wanted = new List<Wanted>();
        private int strips;

        public string folder;
        public bool watch;
        public Action<string, Dictionary<string, object>> report;
        private readonly Queue<(string name, Action<string> done)> shots = new Queue<(string, Action<string>)>();
        private readonly List<Kept> ring = new List<Kept>();
        private readonly Stack<Kept> spare = new Stack<Kept>();
        private RenderTexture full, small, live;
        private float liveAt, quietUntil;
        private int inFlight, suspects;
        public int Rendered, Requested, Received, Skipped, Failed;

        public void Shot(string name, Action<string> done) => shots.Enqueue((name, done));

        private void OnEnable() => StartCoroutine(Loop());

        private IEnumerator Loop()
        {
            var end = new WaitForEndOfFrame();
            while (true)
            {
                yield return end;
                Rendered++;
                bool show = Time.realtimeSinceStartup >= liveAt;
                if (shots.Count == 0 && !show && !watch) continue;
                Fit();
                ScreenCapture.CaptureScreenshotIntoRenderTexture(full);
                while (shots.Count > 0) { var (name, done) = shots.Dequeue(); Save(full, name + ".png", false, done); }
                if (show) { liveAt = Time.realtimeSinceStartup + 0.4f; Graphics.Blit(full, live); Save(live, "live.jpg", true, null); }
                if (watch) { Graphics.Blit(full, small); Watch(Time.frameCount); }
            }
        }

        private void Fit()
        {
            if (full != null && full.width == Screen.width && full.height == Screen.height) return;
            if (full != null) { full.Release(); small.Release(); live.Release(); }
            full = new RenderTexture(Screen.width, Screen.height, 0, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
            // Both keep the game's own shape: a phone game is tall.
            (KeepWidth, KeepHeight) = Sized(KeepLong);
            var (w, h) = Sized(LiveLong);
            small = new RenderTexture(KeepWidth, KeepHeight, 0, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
            live = new RenderTexture(w, h, 0, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
            ring.Clear();
        }

        private static (int, int) Sized(int longest)
        {
            float scale = Mathf.Min(1f, longest / (float)Mathf.Max(Screen.width, Screen.height));
            return (Mathf.Max(8, Mathf.RoundToInt(Screen.width * scale)), Mathf.Max(8, Mathf.RoundToInt(Screen.height * scale)));
        }

        private void Save(RenderTexture source, string file, bool jpg, Action<string> done)
        {
            int width = source.width, height = source.height;
            string path = Path.Combine(folder, file);
            AsyncGPUReadback.Request(source, 0, TextureFormat.RGBA32, request =>
            {
                if (request.hasError) { Failed++; done?.Invoke(null); return; }
                byte[] pixels = Upright(request.GetData<byte>(), width, height);
                if (jpg)
                {
                    // The live picture comes several times a second: encoding it must not cost the game a frame.
                    if (writing) return;
                    writing = true;
                    System.Threading.Tasks.Task.Run(() =>
                    {
                        try { Write(path, Encode(pixels, width, height, true)); } catch (IOException) { } finally { writing = false; }
                    });
                    return;
                }
                try { Write(path, Encode(pixels, width, height, false)); done?.Invoke(file); }
                catch (IOException) { Failed++; done?.Invoke(null); }
            });
        }

        private volatile bool writing;

        internal static byte[] Encode(byte[] pixels, int width, int height, bool jpg) => jpg
                    ? ImageConversion.EncodeArrayToJPG(pixels, UnityEngine.Experimental.Rendering.GraphicsFormat.R8G8B8A8_SRGB, (uint)width, (uint)height, 0, 80)
                    : ImageConversion.EncodeArrayToPNG(pixels, UnityEngine.Experimental.Rendering.GraphicsFormat.R8G8B8A8_SRGB, (uint)width, (uint)height);

        internal static void Write(string path, byte[] image)
        {
            File.WriteAllBytes(path + ".tmp", image);
            if (File.Exists(path)) File.Delete(path);
            File.Move(path + ".tmp", path);
        }

        /// <summary>CaptureScreenshotIntoRenderTexture comes out upside down where the GPU counts rows from the top.</summary>
        private static byte[] Upright(NativeArray<byte> data, int width, int height)
        {
            var result = new byte[data.Length];
            int row = width * 4;
            for (int y = 0; y < height; y++)
                NativeArray<byte>.Copy(data, y * row, result, (SystemInfo.graphicsUVStartsAtTop ? height - 1 - y : y) * row, row);
            for (int i = 3; i < result.Length; i += 4) result[i] = 255;
            return result;
        }

        private void Watch(int frame)
        {
            if (inFlight >= 4) { Skipped++; return; }
            Requested++;
            inFlight++;
            RenderTexture asked = small;
            double at = Time.realtimeSinceStartupAsDouble;
            AsyncGPUReadback.Request(small, 0, TextureFormat.RGBA32, request =>
            {
                inFlight--;
                if (asked != small) return;   // the screen changed its shape meanwhile: this one fits nothing any more
                if (request.hasError) { Failed++; return; }
                Received++;
                NativeArray<byte> data = request.GetData<byte>();
                Kept kept = Spare(data.Length);
                kept.frame = frame;
                kept.at = at;
                data.CopyTo(kept.rgba);
                Gray(kept.rgba, kept.gray);
                ring.Add(kept);
                if (ring.Count > Ring) { if (System.Threading.Volatile.Read(ref ring[0].writing) == 0) spare.Push(ring[0]); ring.RemoveAt(0); }
                Judge();
                for (int i = wanted.Count - 1; i >= 0; i--) if (frame >= wanted[i].frame + StripAfter) { Cut(wanted[i]); wanted.RemoveAt(i); }
            });
        }

        /// <summary>The same few pictures over and over: half a megabyte of garbage a frame would spoil what is measured of the game.</summary>
        private Kept Spare(int length)
        {
            while (spare.Count > 0) { Kept old = spare.Pop(); if (old.rgba.Length == length) return old; }
            return new Kept { rgba = new byte[length], gray = new byte[WatchWidth * WatchHeight] };
        }

        private void Gray(byte[] rgba, byte[] gray)
        {
            for (int y = 0; y < WatchHeight; y++)
                for (int x = 0; x < WatchWidth; x++)
                {
                    int i = (y * KeepHeight / WatchHeight * KeepWidth + x * KeepWidth / WatchWidth) * 4;
                    gray[y * WatchWidth + x] = (byte)((rgba[i] * 54 + rgba[i + 1] * 183 + rgba[i + 2] * 19) >> 8);
                }
        }

        /// <summary>Share of cells that changed clearly between two frames.</summary>
        private static float Changed(byte[] a, byte[] b)
        {
            int n = 0;
            for (int i = 0; i < a.Length; i++) if (Mathf.Abs(a[i] - b[i]) > 14) n++;
            return n / (float)a.Length;
        }

        /// <summary>before → odd (1 to 3 frames) → after, where before and after look alike and the odd ones like neither.</summary>
        private void Judge()
        {
            if (ring.Count < 3 || Time.realtimeSinceStartup < quietUntil) return;
            Kept after = ring[ring.Count - 1];
            for (int odd = 1; odd <= 3 && ring.Count >= odd + 2; odd++)
            {
                Kept before = ring[ring.Count - 2 - odd], first = ring[ring.Count - 1 - odd];
                // A gap in the frames proves nothing about how long it lasted.
                if (after.frame - before.frame != odd + 1) continue;
                float away = Changed(before.gray, first.gray), back = Changed(first.gray, after.gray), same = Changed(before.gray, after.gray);
                if (away < 0.06f || back < 0.06f || same > Mathf.Min(away, back) * 0.25f) continue;
                quietUntil = Time.realtimeSinceStartup + 1f;
                string name = "suspect-" + (++suspects).ToString("00");
                Keep(before, name + "-before.png");
                Keep(first, name + "-odd.png");
                Keep(after, name + "-after.png");
                report?.Invoke("frame_suspect", new Dictionary<string, object>
                {
                    ["name"] = name, ["frame_id"] = first.frame, ["frames"] = odd, ["changed"] = away, ["same"] = same, ["strip"] = Strip("flash", Mathf.Max(0, Time.frameCount - first.frame)),
                    ["files"] = new[] { name + "-before.png", name + "-odd.png", name + "-after.png" },
                });
                return;
            }
        }

        /// <summary>Every frame around this moment, as they were shown. They come a little later, when the frames after it exist: event "strip".</summary>
        /// <returns>Its name, or null when frames are not being watched.</returns>
        public string Strip(string why, int ago = 0)
        {
            if (!watch || strips >= MostStrips) return null;
            int frame = Time.frameCount - ago;
            foreach (Wanted w in wanted) if (Mathf.Abs(w.frame - frame) <= StripAfter) return w.name;
            string name = $"strip-{DateTimeOffset.UtcNow.ToUnixTimeSeconds() % 1000000}-{++strips:00}-{why}";
            wanted.Add(new Wanted { name = name, frame = frame });
            return name;
        }

        private void Cut(Wanted w)
        {
            var part = new List<Kept>();
            foreach (Kept k in ring) if (k.frame >= w.frame - StripBefore && k.frame <= w.frame + StripAfter) part.Add(k);
            if (part.Count < 3) return;
            var frames = new List<object>();
            double zero = part[0].at;
            foreach (Kept k in part) if (k.frame <= w.frame) zero = k.at;
            foreach (Kept k in part)
            {
                System.Threading.Interlocked.Increment(ref k.writing);
                frames.Add(new Dictionary<string, object> { ["file"] = $"{w.name}-{k.frame}.jpg", ["frame"] = k.frame, ["ms"] = (int)Math.Round((k.at - zero) * 1000) });
            }
            int width = KeepWidth, height = KeepHeight;
            bool flip = SystemInfo.graphicsUVStartsAtTop;
            var data = new Dictionary<string, object> { ["name"] = w.name, ["frame_id"] = w.frame, ["frames"] = frames };
            System.Threading.Tasks.Task.Run(() =>
            {
                foreach (Kept k in part)
                {
                    try { File.WriteAllBytes(Path.Combine(folder, $"{w.name}-{k.frame}.jpg"), Encode(Turned(k.rgba, width, height, flip), width, height, true)); }
                    catch (IOException) { }
                    finally { System.Threading.Interlocked.Decrement(ref k.writing); }
                }
                written.Enqueue(data);
            });
        }

        private readonly System.Collections.Concurrent.ConcurrentQueue<Dictionary<string, object>> written = new System.Collections.Concurrent.ConcurrentQueue<Dictionary<string, object>>();

        private void Update()
        {
            while (written.TryDequeue(out var data)) report?.Invoke("strip", data);
        }

        private static byte[] Turned(byte[] rgba, int width, int height, bool flip)
        {
            var upright = new byte[rgba.Length];
            int row = width * 4;
            for (int y = 0; y < height; y++) Buffer.BlockCopy(rgba, y * row, upright, (flip ? height - 1 - y : y) * row, row);
            for (int i = 3; i < upright.Length; i += 4) upright[i] = 255;
            return upright;
        }

        private void Keep(Kept kept, string file)
        {
            byte[] upright = Turned(kept.rgba, KeepWidth, KeepHeight, SystemInfo.graphicsUVStartsAtTop);
            try { File.WriteAllBytes(Path.Combine(folder, file), ImageConversion.EncodeArrayToPNG(upright, UnityEngine.Experimental.Rendering.GraphicsFormat.R8G8B8A8_SRGB, (uint)KeepWidth, (uint)KeepHeight)); }
            catch (IOException) { Failed++; }
        }

        private void OnDestroy()
        {
            if (full != null) full.Release();
            if (small != null) small.Release();
            if (live != null) live.Release();
        }
    }
}
