using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.Controls;

namespace ReproOwl
{
    /// <summary>Watches a person play: every press, drag and key as it happens, so what they did can be walked again later. Changes nothing.</summary>
    public sealed class OwlWitness
    {
        private readonly OwlInput input;
        private readonly OwlObserver observer;
        private readonly Action<string, Dictionary<string, object>> say;
        private readonly Dictionary<InputDevice, float> down = new Dictionary<InputDevice, float>();
        private readonly Dictionary<Key, float> keys = new Dictionary<Key, float>();

        public OwlWitness(OwlInput input, OwlObserver observer, Action<string, Dictionary<string, object>> say) { this.input = input; this.observer = observer; this.say = say; }

        public void Tick()
        {
            float now = Time.realtimeSinceStartup;
            foreach (InputDevice device in InputSystem.devices)
            {
                if (device is UnityEngine.InputSystem.Pointer p && p != input.Own)
                {
                    Vector2 at = p.position.ReadValue();
                    if (p.press.wasPressedThisFrame && at.x >= 0 && at.y >= 0 && at.x <= Screen.width && at.y <= Screen.height)
                    {
                        down[device] = now;
                        say("press", new Dictionary<string, object> { ["xy"] = Share(at), ["hit"] = observer.Hit(at) });
                    }
                    else if (p.press.wasReleasedThisFrame && down.TryGetValue(device, out float since))
                    {
                        down.Remove(device);
                        say("release", new Dictionary<string, object> { ["xy"] = Share(at), ["ms"] = Mathf.RoundToInt((now - since) * 1000f) });
                    }
                }
                else if (device is Keyboard k && k != input.Keys)
                    foreach (KeyControl key in k.allKeys)
                    {
                        if (key == null) continue;
                        if (key.wasPressedThisFrame) keys[key.keyCode] = now;
                        else if (key.wasReleasedThisFrame && keys.TryGetValue(key.keyCode, out float held))
                        {
                            keys.Remove(key.keyCode);
                            say("typed", new Dictionary<string, object> { ["key"] = key.keyCode.ToString(), ["ms"] = Mathf.RoundToInt((now - held) * 1000f) });
                        }
                    }
            }
        }

        private static float[] Share(Vector2 at)
        {
            Vector2 v = OwlInput.FromScreen(at);
            return new[] { Mathf.Clamp01(v.x), Mathf.Clamp01(v.y) };
        }
    }
}
