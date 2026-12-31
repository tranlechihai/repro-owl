using System;
using UnityEngine;

namespace ReproOwl
{
    /// <summary>
    /// The last moments of one moving body, and what is wrong with it: a pose that jumps from one frame to the next, a body that
    /// shakes where it stands, a figure that glides while its legs stand still. Numbers only, so it can be tried without Unity.
    /// </summary>
    public sealed class OwlTrack
    {
        public const int Keep = 200, After = 5;
        private const float Leap = 45f, Calm = 9f, Shake = 0.006f, ShakeTurn = 0.8f, Glide = 0.7f, Still = 0.04f;
        private readonly float[] dt = new float[Keep], biggest = new float[Keep], moved = new float[Keep];
        private readonly int[] leapt = new int[Keep];
        private readonly Vector3[] step = new Vector3[Keep], turn = new Vector3[Keep];
        private Quaternion[] last;
        private Vector3 at, facing;
        private int n;
        private float quiet;

        private int I(int back) => (n - 1 - back) % Keep;   // 0 is now

        /// <returns>null, or (kind, how many frames ago, how much)</returns>
        public (string kind, int ago, float much)? Add(float seconds, Vector3 position, Vector3 forward, Quaternion[] bones, bool walker)
        {
            if (last == null || last.Length != bones.Length || seconds > 0.12f || seconds <= 0f)   // a hitch hides what lay between
            {
                last = (Quaternion[])bones.Clone(); at = position; facing = forward; n = 0;
                return null;
            }
            int i = n++ % Keep, far = 0;
            float most = 0, sum = 0;
            for (int b = 0; b < bones.Length; b++)
            {
                float angle = Between(last[b], bones[b]);
                if (angle > most) most = angle;
                if (angle > Leap) far++;
                sum += angle;
                last[b] = bones[b];
            }
            dt[i] = seconds; biggest[i] = most; leapt[i] = far; moved[i] = bones.Length > 0 ? sum / bones.Length : 0;
            step[i] = position - at; turn[i] = (forward - facing) * Mathf.Rad2Deg;
            at = position; facing = forward;
            quiet -= seconds;
            if (quiet > 0) return null;
            var found = Jumped() ?? Shaking() ?? (walker ? Gliding() : null);
            if (found != null) quiet = 4f;
            return found;
        }

        /// <summary>Quaternion.Angle calls small angles zero; here they matter.</summary>
        private static float Between(Quaternion a, Quaternion b)
        {
            float x = a.x * b.w - a.w * b.x - a.y * b.z + a.z * b.y, y = a.y * b.w - a.w * b.y - a.z * b.x + a.x * b.z, z = a.z * b.w - a.w * b.z - a.x * b.y + a.y * b.x;
            return 2f * (float)Math.Asin(Math.Min(1.0, Math.Sqrt(x * x + y * y + z * z))) * Mathf.Rad2Deg;
        }

        /// <summary>Several limbs far in one frame, calm before and after. A quick move takes several frames, a respawn moves the body too.</summary>
        private (string, int, float)? Jumped()
        {
            if (n < After + 8) return null;
            int k = I(After);
            if (leapt[k] < 3 || step[k].magnitude > 0.5f) return null;
            for (int b = 0; b < After; b++) if (biggest[I(b)] > Calm) return null;
            for (int b = After + 1; b < After + 7; b++) if (biggest[I(b)] > Calm) return null;
            return ("jump", After, biggest[k]);
        }

        /// <summary>Back and forth nearly every frame for half a second, without getting anywhere.</summary>
        private (string, int, float)? Shaking()
        {
            const int Of = 30;
            if (n < Of + 1) return null;
            return Alternates(step, Of, Shake) is float far ? ("shake", 0, far * 100f) : Alternates(turn, Of, ShakeTurn) is float wide ? ("twitch", 0, wide) : ((string, int, float)?)null;
        }

        private float? Alternates(Vector3[] of, int count, float least)
        {
            int back = 0;
            float way = 0;
            Vector3 net = Vector3.zero;
            for (int b = 0; b < count; b++)
            {
                Vector3 now = of[I(b)], was = of[I(b + 1)];
                way += now.magnitude; net += now;
                if (now.magnitude > least && was.magnitude > least && Vector3.Dot(now, was) < -0.5f * now.magnitude * was.magnitude) back++;
            }
            return back >= count * 0.6f && net.magnitude < way * 0.25f ? way / count : (float?)null;
        }

        /// <summary>Walks over the ground for most of a second in one frozen pose.</summary>
        private (string, int, float)? Gliding()
        {
            float time = 0, way = 0;
            for (int b = 0; b < Math.Min(n, Keep); b++)
            {
                int k = I(b);
                Vector3 flat = step[k]; flat.y = 0;
                if (moved[k] > Still || flat.magnitude < Glide * dt[k] || Mathf.Abs(step[k].y) > flat.magnitude) return null;
                time += dt[k]; way += flat.magnitude;
                if (time > 0.8f) return ("glide", 0, way / time);
            }
            return null;
        }
    }
}
