using System;

namespace ReproOwl
{
    /// <summary>
    /// What the runner asked for. A built Player gets it on its command line; the Editor keeps it over the reload that comes with Play.
    /// Empty when a person pressed Play, and then ReproOwl does nothing.
    /// </summary>
    public static class OwlArgs
    {
        public const string Key = "ReproOwl.Args";
        private static string[] all;

        public static string[] All
        {
            get
            {
                if (all != null) return all;
#if UNITY_EDITOR
                all = UnityEditor.SessionState.GetString(Key, "").Split(new[] { '\n' }, StringSplitOptions.RemoveEmptyEntries);
#else
                all = Environment.GetCommandLineArgs();
#endif
                return all;
            }
        }

        public static string Get(string name)
        {
            int i = Array.IndexOf(All, name);
            return i >= 0 && i + 1 < All.Length ? All[i + 1] : null;
        }

        public static bool Has(string name) => Array.IndexOf(All, name) >= 0;
#if UNITY_EDITOR
        [UnityEngine.RuntimeInitializeOnLoadMethod(UnityEngine.RuntimeInitializeLoadType.SubsystemRegistration)]
        private static void Again() => all = null;   // projects that enter Play without a reload keep their statics
#endif
    }
}
