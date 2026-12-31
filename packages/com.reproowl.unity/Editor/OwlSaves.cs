using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Xml.Linq;
using UnityEditor;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace ReproOwl.Editor
{
    /// <summary>
    /// The developer's own progress. Copied aside before the AI plays in the Editor and brought back after, whatever happened in between:
    /// the copy lies in Library, so it survives a crash and is brought back when the project is opened again.
    /// </summary>
    public static class OwlSaves
    {
        private const long Most = 400L << 20, MostKept = 60L << 20;
        private static string Aside => Path.GetFullPath(Path.Combine(Application.dataPath, "../Library/ReproOwl/save"));
        private static string Slot(string name) => Path.GetFullPath(Path.Combine(Application.dataPath, "../Library/ReproOwl", name));
        private static string Mark => Path.Combine(Aside, "complete");
        private static string Data => Application.persistentDataPath;
        private static string Domain => $"unity.{PlayerSettings.companyName}.{PlayerSettings.productName}";

        /// <summary>Null when done, otherwise why it could not be, and then nobody plays.</summary>
        /// `again`: the attempt goes on, so the game finds what it saved the last time it was closed.
        /// `slot`: whose progress that is ("played", "journey", "again"), so that one kind of test never wipes another's.
        /// `from`: a folder kept earlier, to begin on exactly that save. `keep`: a folder to leave a copy of the save this begins with.
        public static string PutAside(bool empty, bool again = false, string slot = "played", string from = null, string keep = null)
        {
            string played = Slot(slot == "journey" || slot == "again" ? slot : "played");
            if (from != null && !File.Exists(Path.Combine(from, "prefs.xml"))) return "Không còn bản save lúc gặp lỗi";
            if (File.Exists(Mark)) return "Bản save cất lần trước chưa trả lại được";
            try
            {
                if (Directory.Exists(Aside)) Directory.Delete(Aside, true);
                Directory.CreateDirectory(Aside);
                if (Directory.Exists(Data))
                {
                    if (Size(Data) > Most) return "Thư mục save lớn hơn 400 MB, chưa cất an toàn được";
                    Copy(Data, Path.Combine(Aside, "data"));
                }
                PlayerPrefs.Save();
                string prefs = Prefs();
                if (prefs == null) return "Không đọc được PlayerPrefs để cất";
                File.WriteAllText(Path.Combine(Aside, "prefs.xml"), prefs);
                File.WriteAllText(Mark, Domain + "\n" + Data + "\n" + Path.GetFileName(played));
                string begin = from ?? (again && File.Exists(Path.Combine(played, "prefs.xml")) ? played : null);
                if (empty || again && begin == null)   // nothing to go on with: a new game, never the developer's own
                {
                    PlayerPrefs.DeleteAll();
                    PlayerPrefs.Save();
                    Clear(Data);
                }
                if (begin != null)
                {
                    Clear(Data);
                    if (Directory.Exists(Path.Combine(begin, "data"))) Copy(Path.Combine(begin, "data"), Data);
                    Write(File.ReadAllText(Path.Combine(begin, "prefs.xml")));
                    if (keep != null && Size(begin) < MostKept) Copy(begin, keep);
                }
                if (begin != played && Directory.Exists(played)) Directory.Delete(played, true);
                return null;
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException) { return "Không cất được save: " + e.Message; }
        }

        public static void BringBack()
        {
            if (!File.Exists(Mark)) return;
            string[] about = File.ReadAllLines(Mark);
            if (about.Length < 2 || about[0] != Domain || about[1] != Data) { Debug.LogWarning("ReproOwl: tên game đã đổi, bản save cất ở " + Aside + " được để nguyên."); return; }
            try
            {
                Remember(Slot(about.Length > 2 ? about[2] : "played"));
                Clear(Data);
                if (Directory.Exists(Path.Combine(Aside, "data"))) Copy(Path.Combine(Aside, "data"), Data);
                Write(File.ReadAllText(Path.Combine(Aside, "prefs.xml")));
                File.Delete(Mark);
                Directory.Delete(Aside, true);
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException) { Debug.LogError("ReproOwl: chưa trả lại được save, bản cất vẫn còn ở " + Aside + ". " + e.Message); }
        }

        /// <summary>What the test itself saved, for when it opens the game again. Losing it only costs the test, never the developer.</summary>
        private static void Remember(string played)
        {
            try
            {
                PlayerPrefs.Save();
                string prefs = Prefs();
                if (Directory.Exists(played)) Directory.Delete(played, true);
                Directory.CreateDirectory(played);
                if (Directory.Exists(Data)) Copy(Data, Path.Combine(played, "data"));
                if (prefs != null) File.WriteAllText(Path.Combine(played, "prefs.xml"), prefs);
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException) { Debug.LogWarning("ReproOwl: không giữ được save của lượt test. " + e.Message); }
        }

        private static long Size(string folder) => new DirectoryInfo(folder).EnumerateFiles("*", SearchOption.AllDirectories).Sum(f => f.Length);

        private static void Clear(string folder)
        {
            var d = new DirectoryInfo(folder);
            if (!d.Exists) return;
            foreach (FileInfo f in d.GetFiles()) f.Delete();
            foreach (DirectoryInfo s in d.GetDirectories()) s.Delete(true);
        }

        private static void Copy(string from, string to)
        {
            Directory.CreateDirectory(to);
            foreach (string f in Directory.GetFiles(from)) File.Copy(f, Path.Combine(to, Path.GetFileName(f)), true);
            foreach (string d in Directory.GetDirectories(from)) Copy(d, Path.Combine(to, Path.GetFileName(d)));
        }

        /// <summary>All of the game's PlayerPrefs as the system keeps them. There is no way to list them from inside Unity.</summary>
        private static string Prefs()
        {
            using (var p = Process.Start(new ProcessStartInfo("/usr/bin/defaults", "export \"" + Domain.Replace("\"", "") + "\" -") { RedirectStandardOutput = true, RedirectStandardError = true, UseShellExecute = false }))
            {
                string text = p.StandardOutput.ReadToEnd();
                p.WaitForExit();
                return p.ExitCode == 0 ? text : "<plist><dict/></plist>";   // no such domain yet: the game never saved any
            }
        }

        private static void Write(string xml)
        {
            PlayerPrefs.DeleteAll();
            int i = xml.IndexOf("<plist", StringComparison.Ordinal);
            List<XElement> all = XElement.Parse(xml.Substring(i)).Element("dict")?.Elements().ToList() ?? new List<XElement>();
            for (int k = 0; k + 1 < all.Count; k += 2)
            {
                string name = all[k].Value, value = all[k + 1].Value;
                switch (all[k + 1].Name.LocalName)
                {
                    case "integer": if (int.TryParse(value, out int n)) PlayerPrefs.SetInt(name, n); break;
                    case "real": PlayerPrefs.SetFloat(name, float.Parse(value, CultureInfo.InvariantCulture)); break;
                    case "string": PlayerPrefs.SetString(name, value); break;
                }
            }
            PlayerPrefs.Save();
        }
    }
}
