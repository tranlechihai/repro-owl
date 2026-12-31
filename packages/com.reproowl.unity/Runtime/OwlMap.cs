using System.Collections;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using UnityEngine;

namespace ReproOwl
{
    /// <summary>
    /// Where a body of this size could walk from here, measured with the game's own colliders: half a metre a step, stairs and slopes as the
    /// player can take them. Closed doors are remembered as doors: what lies behind them is part of the level, but nobody walks through.
    /// </summary>
    public sealed class OwlMap
    {
        public sealed class Cell
        {
            public Vector3 at;
            public readonly List<Cell> next = new List<Cell>(4);
            public bool door, walked;
            public int mark;
        }

        public const float Step = 0.5f;
        private const int Most = 9000;
        private static readonly Regex Door = new Regex(@"(?i)door|gate|\bcua\b|cửa|shutter|elevator|hatch", RegexOptions.Compiled);
        private static readonly RaycastHit[] hits = new RaycastHit[24];
        private readonly Dictionary<(int, int), List<Cell>> grid = new Dictionary<(int, int), List<Cell>>();
        public readonly List<Cell> cells = new List<Cell>();
        public bool Full { get; private set; }
        public float Eye { get; private set; }
        private readonly Transform body;
        private Vector3 origin;
        private readonly float radius, height, climb, steep;
        private readonly int mask;
        private int marks;

        public OwlMap(Transform body, Camera view)
        {
            this.body = body;
            radius = 0.28f; height = 1.7f; climb = 0.35f; steep = 50f;
            if (body.GetComponent<CharacterController>() is CharacterController c && c != null)
            {
                float s = Mathf.Abs(body.lossyScale.y);
                (radius, height, climb, steep) = (c.radius * s, c.height * s, Mathf.Max(0.1f, c.stepOffset * s), c.slopeLimit);
                origin = body.TransformPoint(c.center) - Vector3.up * height * 0.5f;
            }
            else if (body.GetComponentInChildren<CapsuleCollider>() is CapsuleCollider k && k != null)
            {
                (radius, height) = (k.bounds.extents.x, k.bounds.size.y);
                origin = new Vector3(k.bounds.center.x, k.bounds.min.y, k.bounds.center.z);
            }
            else origin = body.position;
            height = Mathf.Clamp(height, 0.5f, 3f);
            radius = Mathf.Clamp(radius * 0.92f, 0.1f, 0.6f);
            Eye = view.transform.IsChildOf(body) ? Mathf.Clamp(view.transform.position.y - origin.y, 0.4f, 2.4f) : Mathf.Min(1.6f, height * 0.92f);
            for (int layer = 0; layer < 32; layer++) if (!Physics.GetIgnoreLayerCollision(body.gameObject.layer, layer)) mask |= 1 << layer;
        }

        /// <summary>Grows from where the player stands, nearest first, a few milliseconds a frame.</summary>
        public IEnumerator Grow()
        {
            if (!Ground(origin + Vector3.up * 0.3f, 3f, out Vector3 start)) return Spread(new Queue<Cell>(), 0);
            origin = start;
            var line = new Queue<Cell>();
            line.Enqueue(Add(start, 0, 0, false));
            return Spread(line, Most);
        }

        /// <summary>A door was opened, somebody stepped out of the way: every edge of the map is tried once more, and what lies behind it is added.</summary>
        public IEnumerator Again()
        {
            Full = false;
            return Spread(new Queue<Cell>(cells.FindAll(c => c.next.Count < 4)), Mathf.Min(cells.Count + 2000, Most + 4000));
        }

        private IEnumerator Spread(Queue<Cell> line, int most)
        {
            float until = Time.realtimeSinceStartup + 0.004f;
            while (line.Count > 0)
            {
                Cell c = line.Dequeue();
                int x = Mathf.RoundToInt((c.at.x - origin.x) / Step), z = Mathf.RoundToInt((c.at.z - origin.z) / Step);
                for (int way = 0; way < 4; way++)
                {
                    int i = x + (way == 0 ? 1 : way == 1 ? -1 : 0), j = z + (way == 2 ? 1 : way == 3 ? -1 : 0);
                    var there = new Vector3(origin.x + i * Step, c.at.y, origin.z + j * Step);
                    Cell old = At(i, j, c.at.y);
                    if (old != null && c.next.Contains(old)) continue;
                    if (!Ground(there + Vector3.up * (climb + 0.1f), climb + 0.75f, out Vector3 floor)) continue;
                    if (!Clear(c.at, floor, out bool door)) continue;
                    if (old == null)
                    {
                        if (cells.Count >= most) { Full = true; continue; }
                        old = Add(floor, i, j, c.door || door);
                        line.Enqueue(old);
                    }
                    if (!door) { c.next.Add(old); if (!old.next.Contains(c)) old.next.Add(c); }
                    if (!door && !c.door && old.door) { old.door = false; line.Enqueue(old); }   // there is a way round the door
                }
                if (Time.realtimeSinceStartup > until) { yield return null; until = Time.realtimeSinceStartup + 0.004f; }
            }
        }

        private Cell Add(Vector3 at, int i, int j, bool door)
        {
            var c = new Cell { at = at, door = door };
            if (!grid.TryGetValue((i, j), out var column)) grid[(i, j)] = column = new List<Cell>(1);
            column.Add(c);
            cells.Add(c);
            return c;
        }

        private Cell At(int i, int j, float y)
        {
            if (!grid.TryGetValue((i, j), out var column)) return null;
            foreach (Cell c in column) if (Mathf.Abs(c.at.y - y) < 0.9f) return c;
            return null;
        }

        private bool Own(Collider c) => c.transform.IsChildOf(body) || c is CharacterController;

        private bool Ground(Vector3 from, float down, out Vector3 floor)
        {
            floor = default;
            int n = Physics.RaycastNonAlloc(from, Vector3.down, hits, down, mask, QueryTriggerInteraction.Ignore);
            float best = float.MaxValue;
            for (int i = 0; i < n; i++)
                if (hits[i].distance < best && !Own(hits[i].collider) && Vector3.Angle(hits[i].normal, Vector3.up) <= steep + 2f) { best = hits[i].distance; floor = hits[i].point; }
            return best < float.MaxValue;
        }

        /// <summary>Could the body go straight from one spot to the other?</summary>
        public bool Clear(Vector3 a, Vector3 b, out bool door)
        {
            door = false;
            float low = climb + radius + 0.02f, high = Mathf.Max(low + 0.01f, height - radius);
            Vector3 way = b - a;
            float far = way.magnitude;
            int n = Physics.CapsuleCastNonAlloc(a + Vector3.up * low, a + Vector3.up * high, radius, way.normalized, hits, far, mask, QueryTriggerInteraction.Ignore);
            for (int i = 0; i < n; i++)
            {
                Collider c = hits[i].collider;
                if (Own(c)) continue;
                if (!Named(c.transform)) return false;
                door = true;
            }
            return true;
        }

        private static bool Named(Transform t)
        {
            for (int up = 0; t != null && up < 3; up++, t = t.parent) if (Door.IsMatch(t.name) && !Regex.IsMatch(t.name, "(?i)frame|wall|khung|tường")) return true;
            return false;
        }

        // ------------------------------------------------------------------ finding the way

        public Cell Nearest(Vector3 p, float within = 3f)
        {
            Cell best = null;
            float far = within * within;
            foreach (Cell c in cells)
            {
                float d = (c.at - p).sqrMagnitude;
                if (d < far) { far = d; best = c; }
            }
            return best;
        }

        public void Walked(Vector3 feet)
        {
            foreach (Cell c in cells) if (!c.walked && (c.at - feet).sqrMagnitude < 1.1f) c.walked = true;
        }

        /// <summary>The shortest way to the nearest spot that fits, or as near to `towards` as can be walked.</summary>
        public List<Vector3> Way(Vector3 from, System.Func<Cell, bool> fits, Vector3? towards = null)
        {
            Cell start = Nearest(from);
            if (start == null) return null;
            int now = ++marks;
            var came = new Dictionary<Cell, Cell>();
            var line = new Queue<Cell>();
            line.Enqueue(start);
            start.mark = now;
            Cell end = null;
            float near = float.MaxValue;
            while (line.Count > 0)
            {
                Cell c = line.Dequeue();
                if (towards != null) { float d = (c.at - towards.Value).sqrMagnitude; if (d < near) { near = d; end = c; } }
                else if (fits(c)) { end = c; break; }
                foreach (Cell o in c.next) if (o.mark != now) { o.mark = now; came[o] = c; line.Enqueue(o); }
            }
            if (end == null) return null;
            var way = new List<Vector3>();
            for (Cell c = end; c != null; c = came.TryGetValue(c, out Cell b) ? b : null) way.Add(c.at);
            way.Reverse();
            return Straight(way);
        }

        private List<Vector3> Straight(List<Vector3> way)
        {
            var result = new List<Vector3>();
            for (int i = 0; i < way.Count - 1;)
            {
                int far = Mathf.Min(way.Count - 1, i + 14);
                while (far > i + 1 && (Mathf.Abs(way[far].y - way[i].y) > 0.05f || !Clear(way[i], way[far], out bool door) || door)) far--;
                result.Add(way[far]);
                i = far;
            }
            return result;
        }

        /// <summary>The body could not pass here although nothing solid was measured.</summary>
        public void Shut(Vector3 at)
        {
            foreach (Cell c in cells) if ((c.at - at).sqrMagnitude < 0.36f) { foreach (Cell o in c.next) o.next.Remove(c); c.next.Clear(); }
        }

        /// <summary>For drawing: a metre a square. [x, z, 0 seen only | 1 walked | 2 behind a door]</summary>
        public List<object> Picture()
        {
            var squares = new Dictionary<(int, int), int>();
            foreach (Cell c in cells)
            {
                var key = (Mathf.FloorToInt(c.at.x), Mathf.FloorToInt(c.at.z));
                int kind = c.walked ? 1 : c.door ? 2 : 0;
                if (!squares.TryGetValue(key, out int old) || kind == 1 || old == 2 && kind == 0) squares[key] = kind;
            }
            var result = new List<object>(squares.Count);
            foreach (var pair in squares) result.Add(new[] { pair.Key.Item1, pair.Key.Item2, pair.Value });
            return result;
        }

        public (int all, int walked, int behind) Count()
        {
            int walked = 0, behind = 0;
            foreach (Cell c in cells) { if (c.walked) walked++; if (c.door) behind++; }
            return (cells.Count, walked, behind);
        }
    }
}
