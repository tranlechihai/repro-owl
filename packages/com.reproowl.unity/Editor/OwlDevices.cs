using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using UnityEditor;
using UnityEngine;

namespace ReproOwl.Editor
{
    /// <summary>
    /// Unity's own Device Simulator, driven from code: another phone means another resolution, density, notch and safe area for the running
    /// game. Unity has no public call for this, so it goes through the simulator's internals; where those differ it says "no devices"
    /// and everything else goes on working.
    /// </summary>
    public static class OwlDevices
    {
        private const BindingFlags Any = BindingFlags.Instance | BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic;
        private static readonly Type window = Find("UnityEditor.DeviceSimulation.SimulatorWindow"), loader = Find("UnityEditor.DeviceSimulation.DeviceLoader");
        private static EditorWindow opened;

        private static Type Find(string name) => AppDomain.CurrentDomain.GetAssemblies().Select(a => a.GetType(name)).FirstOrDefault(t => t != null);

        private static object Get(object o, string member)
        {
            if (o == null) return null;
            Type t = o.GetType();
            return t.GetProperty(member, Any)?.GetValue(o) ?? t.GetField(member, Any)?.GetValue(o);
        }

        private static EditorWindow Current => window == null ? null : Resources.FindObjectsOfTypeAll(window).OfType<EditorWindow>().FirstOrDefault();

        private static IList Assets()
        {
            try
            {
                EditorWindow w = Current;
                if (w != null && Get(Get(w, "main"), "devices") is IList live && live.Count > 0) return live;
                return loader?.GetMethods(Any).FirstOrDefault(m => m.IsStatic && m.GetParameters().Length == 0 && typeof(IList).IsAssignableFrom(m.ReturnType))?.Invoke(null, null) as IList ?? new object[0];
            }
            catch (Exception e) when (e is TargetInvocationException || e is InvalidOperationException) { return new object[0]; }
        }

        private static string Name(object asset) => Get(Get(asset, "deviceInfo"), "friendlyName") as string ?? "";

        private static Dictionary<string, object> About(object asset)
        {
            object info = Get(asset, "deviceInfo"), screen = (Get(info, "screens") as IList)?[0];
            return new Dictionary<string, object> { ["name"] = Name(asset), ["width"] = Get(screen, "width"), ["height"] = Get(screen, "height"), ["dpi"] = Get(screen, "dpi") };
        }

        public static List<object> List() => Assets().Cast<object>().Where(a => a != null && Name(a).Length > 0).Select(a => (object)About(a)).ToList();

        /// <summary>The phone shown now, "" when the plain Game view is in use.</summary>
        public static string Now()
        {
            EditorWindow w = Current;
            return w == null ? "" : Name(Get(Get(w, "main"), "currentDevice"));
        }

        public static Dictionary<string, object> Show(string name)
        {
            if (window == null) return null;
            EditorWindow w = Current;
            if (w == null)
            {
                // Beside the Game view, so nothing the developer arranged is moved.
                Type game = Find("UnityEditor.GameView");
                MethodInfo beside = typeof(EditorWindow).GetMethods().First(m => m.Name == "GetWindow" && m.IsGenericMethod && m.GetParameters().Length == 1 && m.GetParameters()[0].ParameterType == typeof(Type[]));
                w = opened = (EditorWindow)beside.MakeGenericMethod(window).Invoke(null, new object[] { new[] { game } });
            }
            w.Show();
            w.Focus();
            object main = Get(w, "main");
            IList all = Get(main, "devices") as IList;
            if (all == null) return null;
            for (int i = 0; i < all.Count; i++)
                if (Name(all[i]) == name)
                {
                    main.GetType().GetProperty("deviceIndex", Any).SetValue(main, i);
                    w.Repaint();
                    return About(all[i]);
                }
            return null;
        }

        /// <summary>As it was: the window closed when it was opened here, otherwise its old phone.</summary>
        public static void Back(string was)
        {
            EditorWindow w = Current;
            if (w == null) return;
            if (was.Length > 0) { if (Now() != was) Show(was); }
            else w.Close();
            opened = null;
        }
    }
}
