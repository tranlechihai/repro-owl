using System;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Build.Reporting;
using UnityEngine;

namespace ReproOwl.Editor
{
    /// <summary>
    /// Builds a Player. -reproowlOutput path/App.app, and -reproowlQa 1 to include the agent (REPROOWL_QA is passed to this one
    /// build only; the project's own defines are never edited).
    /// </summary>
    public static class QaBuild
    {
        public const string Define = "REPROOWL_QA";

        private static string Arg(string name)
        {
            string[] args = Environment.GetCommandLineArgs();
            int i = Array.IndexOf(args, name);
            return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
        }

        public static void FromCommandLine()
        {
            string output = Arg("-reproowlOutput");
            if (string.IsNullOrEmpty(output)) throw new ArgumentException("-reproowlOutput is missing");
            Mac(output, Arg("-reproowlQa") == "1");
        }

        public static void Mac(string output, bool qa)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(output)));
            BuildReport report = BuildPipeline.BuildPlayer(new BuildPlayerOptions
            {
                scenes = EditorBuildSettings.scenes.Where(s => s.enabled).Select(s => s.path).ToArray(),
                target = BuildTarget.StandaloneOSX,
                locationPathName = output,
                options = qa ? BuildOptions.Development : BuildOptions.None,
                extraScriptingDefines = qa ? new[] { Define } : new string[0],
            });
            Debug.Log("ReproOwl build " + (qa ? "QA" : "plain") + ": " + report.summary.result + ", errors " + report.summary.totalErrors + ", " + report.summary.totalTime);
            if (report.summary.result != BuildResult.Succeeded) throw new Exception("ReproOwl: the build failed.");
        }
    }
}
