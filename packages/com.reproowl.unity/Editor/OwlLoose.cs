using System;
using System.Collections.Generic;

namespace ReproOwl.Editor
{
    /// <summary>
    /// Which pieces of a model touch nothing else? Its surface is laid into a grid of small cells; cells that lie side by side are one piece.
    /// Plain arithmetic without Unity, so it can be tried on any model outside the Editor.
    /// </summary>
    public static class OwlLoose
    {
        public const int Cells = 64;   // along the longest side: a gap has to be wider than a sixty-fourth of the thing

        public struct Piece { public float x, y, z, size, share; }   // the middle and the longest side as parts of the whole (0 to 1), and how much of the surface it is

        /// <param name="p">x, y, z of three corners per triangle.</param>
        /// <returns>Every piece except the largest, the largest of these first. Empty when all hangs together.</returns>
        public static List<Piece> Find(float[] p)
        {
            var result = new List<Piece>();
            if (p.Length < 9) return result;
            float[] lo = { float.MaxValue, float.MaxValue, float.MaxValue }, hi = { float.MinValue, float.MinValue, float.MinValue };
            for (int i = 0; i < p.Length; i++) { lo[i % 3] = Math.Min(lo[i % 3], p[i]); hi[i % 3] = Math.Max(hi[i % 3], p[i]); }
            float longest = Math.Max(hi[0] - lo[0], Math.Max(hi[1] - lo[1], hi[2] - lo[2]));
            if (!(longest > 0) || float.IsInfinity(longest)) return result;
            float cell = longest / Cells;
            const int N = Cells + 3;
            var used = new bool[N * N * N];
            int At(float x, float y, float z) => 1 + (int)((x - lo[0]) / cell) + N * (1 + (int)((y - lo[1]) / cell) + N * (1 + (int)((z - lo[2]) / cell)));
            for (int i = 0; i + 8 < p.Length; i += 9)
            {
                float side = 0;
                for (int k = 0; k < 3; k++)
                {
                    int a = i + k * 3, b = i + (k + 1) % 3 * 3;
                    side = Math.Max(side, (float)Math.Sqrt((p[a] - p[b]) * (p[a] - p[b]) + (p[a + 1] - p[b + 1]) * (p[a + 1] - p[b + 1]) + (p[a + 2] - p[b + 2]) * (p[a + 2] - p[b + 2])));
                }
                int steps = Math.Max(1, (int)Math.Ceiling(side / (cell * 0.7f)));
                for (int u = 0; u <= steps; u++)
                    for (int v = 0; v <= steps - u; v++)
                    {
                        float s = (float)u / steps, t = (float)v / steps, r = 1 - s - t;
                        used[At(p[i] * r + p[i + 3] * s + p[i + 6] * t, p[i + 1] * r + p[i + 4] * s + p[i + 7] * t, p[i + 2] * r + p[i + 5] * s + p[i + 8] * t)] = true;
                    }
            }
            int all = 0, most = -1;
            var counts = new List<int>();
            var open = new Stack<int>();
            for (int start = 0; start < used.Length; start++)
            {
                if (!used[start]) continue;
                int count = 0, x0 = N, y0 = N, z0 = N, x1 = 0, y1 = 0, z1 = 0;
                used[start] = false;
                open.Push(start);
                while (open.Count > 0)
                {
                    int c = open.Pop(), x = c % N, y = c / N % N, z = c / N / N;
                    count++;
                    x0 = Math.Min(x0, x); x1 = Math.Max(x1, x); y0 = Math.Min(y0, y); y1 = Math.Max(y1, y); z0 = Math.Min(z0, z); z1 = Math.Max(z1, z);
                    for (int dz = -1; dz <= 1; dz++) for (int dy = -1; dy <= 1; dy++) for (int dx = -1; dx <= 1; dx++)
                    {
                        int next = c + dx + N * (dy + N * dz);
                        if (next < 0 || next >= used.Length || !used[next]) continue;
                        used[next] = false;
                        open.Push(next);
                    }
                }
                float Middle(int a, int b, int k) => Math.Min(1, ((a + b) / 2f - 0.5f) * cell / Math.Max(cell, hi[k] - lo[k]));
                result.Add(new Piece { x = Middle(x0, x1, 0), y = Middle(y0, y1, 1), z = Middle(z0, z1, 2), size = Math.Max(x1 - x0, Math.Max(y1 - y0, z1 - z0)) / (float)Cells, share = count });
                all += count;
                if (most < 0 || count > result[most].share) most = result.Count - 1;
            }
            result.RemoveAt(most);
            for (int i = 0; i < result.Count; i++) { Piece q = result[i]; q.share /= all; result[i] = q; }
            result.Sort((a, b) => b.share.CompareTo(a.share));
            return result;
        }
    }
}
