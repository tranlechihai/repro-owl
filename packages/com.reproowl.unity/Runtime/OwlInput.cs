using System.Collections.Generic;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.LowLevel;

namespace ReproOwl
{
    /// <summary>
    /// A mouse and a keyboard of the bot's own. The game cannot tell them from real ones, so a press only works where a player's
    /// would. The machine's own devices are switched off for the session: a hand on the desk must not change a test.
    /// </summary>
    public sealed class OwlInput
    {
        private readonly Mouse mouse;
        private readonly Keyboard keyboard;
        private readonly HashSet<Key> held = new HashSet<Key>();
        private readonly List<InputDevice> silenced = new List<InputDevice>();
        private readonly InputSettings.BackgroundBehavior before;
        private bool left, right;
        /// <summary>A person has the controls: their mouse and keyboard work, the bot's stay still.</summary>
        public bool Given { get; private set; }
        public Mouse Own => mouse;
        public Keyboard Keys => keyboard;
        public Vector2 Pointer { get; private set; }
        public bool Held => left;

        public OwlInput()
        {
            before = InputSystem.settings.backgroundBehavior;
            InputSystem.settings.backgroundBehavior = InputSettings.BackgroundBehavior.IgnoreFocus;
            foreach (InputDevice device in InputSystem.devices.ToArray()) Silence(device);
            InputSystem.onDeviceChange += OnDeviceChange;
            mouse = InputSystem.AddDevice<Mouse>("ReproOwl Mouse");
            keyboard = InputSystem.AddDevice<Keyboard>("ReproOwl Keyboard");
            mouse.MakeCurrent();
            keyboard.MakeCurrent();
            Pointer = new Vector2(Screen.width * 0.5f, Screen.height * 0.5f);
        }

        private void OnDeviceChange(InputDevice device, InputDeviceChange change)
        {
            if (!Given && (change == InputDeviceChange.Added || change == InputDeviceChange.Enabled)) Silence(device);
        }

        private void Silence(InputDevice device)
        {
            if (!device.native || !device.enabled || !(device is UnityEngine.InputSystem.Pointer || device is Keyboard || device is Gamepad)) return;
            InputSystem.DisableDevice(device);
            if (!silenced.Contains(device)) silenced.Add(device);
        }

        public void Give()
        {
            if (Given) return;
            ReleaseAll();
            Given = true;
            foreach (InputDevice device in silenced) if (device.added) InputSystem.EnableDevice(device);
            silenced.Clear();
        }

        public void TakeBack()
        {
            if (!Given) return;
            Given = false;
            foreach (InputDevice device in InputSystem.devices.ToArray()) Silence(device);
            mouse.MakeCurrent();
            keyboard.MakeCurrent();
        }

        public void Dispose()
        {
            ReleaseAll();
            InputSystem.onDeviceChange -= OnDeviceChange;
            InputSystem.RemoveDevice(mouse);
            InputSystem.RemoveDevice(keyboard);
            foreach (InputDevice device in silenced) if (device.added) InputSystem.EnableDevice(device);
            InputSystem.settings.backgroundBehavior = before;
        }

        /// <summary>0..1 from the top left, as in the protocol, to screen pixels.</summary>
        public static Vector2 ToScreen(Vector2 xy) => new Vector2(xy.x * Screen.width, (1f - xy.y) * Screen.height);
        public static Vector2 FromScreen(Vector2 p) => new Vector2(p.x / Mathf.Max(1, Screen.width), 1f - p.y / Mathf.Max(1, Screen.height));

        public void MoveTo(Vector2 screen)
        {
            Vector2 delta = screen - Pointer;
            Pointer = screen;
            Send(delta);
        }

        /// <summary>Drag motion without the pointer leaving its place (a look servo would run off the screen).</summary>
        public void Nudge(Vector2 delta) => Send(delta);

        public void Left(bool down) { left = down; Send(Vector2.zero); }
        public void Right(bool down) { right = down; Send(Vector2.zero); }

        private void Send(Vector2 delta)
        {
            var state = new MouseState { position = Pointer, delta = delta };
            state = state.WithButton(MouseButton.Left, left).WithButton(MouseButton.Right, right);
            InputSystem.QueueStateEvent(mouse, state);
        }

        public void Press(Key key, bool down)
        {
            if (down ? !held.Add(key) : !held.Remove(key)) return;
            SendKeys();
        }

        private void SendKeys()
        {
            var keys = new Key[held.Count];
            held.CopyTo(keys);
            InputSystem.QueueStateEvent(keyboard, new KeyboardState(keys));
        }

        public void ReleaseAll()
        {
            left = right = false;
            held.Clear();
            if (mouse.added) Send(Vector2.zero);
            if (keyboard.added) SendKeys();
        }
    }
}
