using System.Collections;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace ReproOwl
{
    /// <summary>
    /// How this game's player is walked and turned, found out by trying: keys, a stick drawn on the screen; the mouse with the
    /// right button, alone, or dragged over the screen. Everything goes through real input; whether it worked is read from where the body is.
    /// </summary>
    public sealed class OwlMoves
    {
        public const string None = "none", Keys = "keys", Stick = "stick", Right = "right", Free = "free", Drag = "drag";
        /// <summary>Things drawn on the screen to steer with. Pressing them like a button does nothing.</summary>
        public static readonly Regex Steering = new Regex(@"(?i)joy.?stick|\bstick\b|d.?pad|(move|look|touch|camera).?(pad|stick|surface|area|zone)", RegexOptions.Compiled);

        public string Walk { get; private set; }
        public string Look { get; private set; }
        public float Degrees { get; private set; } = 0.13f;
        public float Speed { get; private set; }
        public bool Known => Walk != null;
        /// <summary>One finger cannot hold the stick and turn the head at the same time.</summary>
        public bool Both => Look != None && !(Walk == Stick && Look == Drag);

        private readonly OwlInput input;
        private readonly GameAdapter game;
        private Vector2 stick;
        private Vector2 finger;
        private bool turning;

        public OwlMoves(OwlInput input, GameAdapter game)
        {
            this.input = input;
            this.game = game;
        }

        /// <summary>A game's own adapter says how it is steered, so there is nothing to find out.</summary>
        public void Given() { Walk = Keys; Look = Right; Degrees = game.LookDegreesPerPixel; Speed = 2f; }

        /// <summary>Tried where nobody can walk (at a desk, in a talk), it finds nothing. That is no reason to forget what worked in the room before: `Kept` says so.</summary>
        public bool Kept { get; private set; }

        public IEnumerator Learn()
        {
            var (walk, look, degrees, speed) = (Walk, Look, Degrees, Speed);
            Kept = false;
            IEnumerator find = Find();
            while (find.MoveNext()) yield return find.Current;
            if (Walk != None || walk == null || walk == None) yield break;
            (Walk, Look, Degrees, Speed) = (walk, look, degrees, speed);
            Kept = true;
        }

        private IEnumerator Find()
        {
            Walk = Look = null;
            Transform body = game.Body;
            Camera view = game.View;
            if (body == null || view == null) { Walk = Look = None; yield break; }
            foreach (string way in new[] { Keys, Stick })
            {
                if (way == Stick && !FindStick()) continue;
                foreach (Vector2 dir in new[] { Vector2.up, Vector2.down, Vector2.right })   // there may be a wall in front
                {
                    Vector3 was = body.position;
                    float t = 0;
                    Walk = way;
                    for (; t < 0.45f; t += Time.unscaledDeltaTime) { Push(dir); yield return null; if (body == null) { Walk = Look = None; yield break; } }
                    Push(Vector2.zero);
                    float went = OwlObserver.Flat(body.position - was).magnitude;
                    if (went > 0.2f && went < 12f) { Speed = went / t; break; }
                    Walk = null;
                    yield return null;
                }
                if (Walk != null) break;
            }
            Walk = Walk ?? None;
            foreach (string way in new[] { Right, Free, Drag })
            {
                Look = way;
                Turn(true);
                yield return null;
                yield return null;
                if (view == null) break;
                float was = view.transform.eulerAngles.y;
                for (int i = 0; i < 6; i++) { Swivel(new Vector2(12f, 0)); yield return null; }
                yield return null;
                yield return null;
                if (view == null) break;
                float turned = Mathf.DeltaAngle(was, view.transform.eulerAngles.y);
                Turn(false);
                yield return null;
                if (Mathf.Abs(turned) > 1.5f) { Degrees = turned / 72f; yield break; }
            }
            Turn(false);
            Look = None;
        }

        /// <summary>Which way to go as the player sees it: x to the right, y ahead. Zero lets go.</summary>
        public void Push(Vector2 dir)
        {
            if (Walk == Keys)
            {
                input.Press(Key.W, dir.y > 0.38f);
                input.Press(Key.S, dir.y < -0.38f);
                input.Press(Key.D, dir.x > 0.38f);
                input.Press(Key.A, dir.x < -0.38f);
            }
            else if (Walk == Stick)
            {
                if (dir == Vector2.zero) { if (input.Held) input.Left(false); return; }
                if (!input.Held) { input.MoveTo(stick); input.Left(true); return; }
                input.MoveTo(stick + dir * Mathf.Min(Screen.width, Screen.height) * 0.11f);
            }
        }

        public void Turn(bool on)
        {
            if (on == turning) return;
            turning = on;
            if (Look == Right) { if (on) input.MoveTo(new Vector2(Screen.width * 0.5f, Screen.height * 0.5f)); input.Right(on); }
            else if (Look == Drag)
            {
                if (on) { finger = new Vector2(Screen.width * 0.72f, Screen.height * 0.5f); input.MoveTo(finger); }
                input.Left(on);
            }
        }

        public void Swivel(Vector2 pixels)
        {
            if (Look != Drag) { input.Nudge(pixels); return; }
            finger += pixels;
            if (finger.x < Screen.width * 0.52f || finger.x > Screen.width * 0.97f || finger.y < Screen.height * 0.1f || finger.y > Screen.height * 0.9f)
            {
                input.Left(false);   // the finger reached the edge: lift it and start again
                finger = new Vector2(Screen.width * 0.72f, Screen.height * 0.5f);
                input.MoveTo(finger);
                input.Left(true);
                return;
            }
            input.MoveTo(finger);
        }

        public void Rest()
        {
            Push(Vector2.zero);
            Turn(false);
        }

        private bool FindStick()
        {
            foreach (MonoBehaviour b in Object.FindObjectsByType<MonoBehaviour>(FindObjectsInactive.Exclude, FindObjectsSortMode.InstanceID))
            {
                if (!b.isActiveAndEnabled || !(b is IDragHandler) || !(b.transform is RectTransform rect) || b is ScrollRect || b is Selectable) continue;
                if (!Regex.IsMatch(b.name + " " + b.GetType().Name, @"(?i)joy|stick|move|d.?pad") || Regex.IsMatch(b.name, "(?i)look|camera|aim")) continue;
                Canvas canvas = b.GetComponentInParent<Canvas>();
                Camera camera = canvas == null || canvas.rootCanvas.renderMode == RenderMode.ScreenSpaceOverlay ? null : canvas.rootCanvas.worldCamera;
                stick = RectTransformUtility.WorldToScreenPoint(camera, rect.TransformPoint(rect.rect.center));
                return true;
            }
            return false;
        }

        // ------------------------------------------------------------------ whose body it is

        private static Transform known;
        private static float again;

        /// <summary>The body the player walks with: what carries the camera, or else what the game calls its player, or the only one there is.</summary>
        public static Transform Body(Camera view)
        {
            if (known != null && known.gameObject.activeInHierarchy && Time.realtimeSinceStartup < again) return known;
            if (Time.realtimeSinceStartup < again) return null;
            again = Time.realtimeSinceStartup + 0.7f;
            known = null;
            if (view == null || view.orthographic) return null;
            var all = new List<Component>();
            foreach (CharacterController c in Object.FindObjectsByType<CharacterController>(FindObjectsInactive.Exclude, FindObjectsSortMode.InstanceID)) if (c.enabled) all.Add(c);
            foreach (Component c in all) if (view.transform.IsChildOf(c.transform)) return known = c.transform;
            Rigidbody carries = view.GetComponentInParent<Rigidbody>();
            if (carries != null) return known = carries.transform;
            foreach (Rigidbody r in Object.FindObjectsByType<Rigidbody>(FindObjectsInactive.Exclude, FindObjectsSortMode.InstanceID)) if (Mine(r)) all.Add(r);
            Component best = null;
            foreach (Component c in all)
                if (Mine(c) && (best == null || (c.transform.position - view.transform.position).sqrMagnitude < (best.transform.position - view.transform.position).sqrMagnitude)) best = c;
            if (best == null && all.Count == 1 && (all[0].transform.position - view.transform.position).magnitude < 15f) best = all[0];
            return known = best != null ? best.transform : null;
        }

        private static bool Mine(Component c) => c.CompareTag("Player") || Regex.IsMatch(c.name, @"(?i)^(the.?)?(player|hero|main.?char)");
    }
}
