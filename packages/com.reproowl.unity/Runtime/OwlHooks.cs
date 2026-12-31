using System;
using System.Collections.Generic;

namespace ReproOwl
{
    /// <summary>What only the Editor can do for a running game. The Editor assembly fills these in; in a built Player they stay null.</summary>
    public static class OwlHooks
    {
        /// <summary>Shows the game on another simulated phone. Returns its description, or null when there is no such phone.</summary>
        public static Func<string, Dictionary<string, object>> Device;
        /// <summary>The heaviest calls of the slowest of the last frames, from the profiler, and how much of it was this agent.</summary>
        public static Func<(List<object> calls, float ours)> HeavyCalls;
        /// <summary>Which calls left garbage in the last frame, in bytes, without this agent's own.</summary>
        public static Action<Dictionary<string, double>> Garbage;
        /// <summary>Leaves Play mode.</summary>
        public static Action Leave;
    }
}
