using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace ReproOwl
{
    /// <summary>Follows the bodies the player can see, frame by frame, after everything has moved. Reads only.</summary>
    [DefaultExecutionOrder(32000)]
    public sealed class OwlMotion : MonoBehaviour
    {
        private const int Most = 8;
        private const float Far = 20f;
        private static readonly HumanBodyBones[] Main =
        {
            HumanBodyBones.Hips, HumanBodyBones.Spine, HumanBodyBones.Head, HumanBodyBones.LeftUpperArm, HumanBodyBones.RightUpperArm, HumanBodyBones.LeftLowerArm, HumanBodyBones.RightLowerArm,
            HumanBodyBones.LeftUpperLeg, HumanBodyBones.RightUpperLeg, HumanBodyBones.LeftLowerLeg, HumanBodyBones.RightLowerLeg,
        };

        private sealed class Followed { public Animator who; public Transform root; public SkinnedMeshRenderer skin; public Transform[] bones; public Quaternion[] pose; public bool walker; public OwlTrack track = new OwlTrack(); }

        public Func<Camera> view;
        public Func<bool> paused;
        public Action<string, Dictionary<string, object>> report;
        public Func<string, int, string> strip;
        private Vector3 eyeAt, eyeTo;
        private readonly Dictionary<Animator, Followed> all = new Dictionary<Animator, Followed>();
        private float lookAt;
        private int told;

        private void LateUpdate()
        {
            if (told >= 20 || Time.timeScale == 0f || paused != null && paused()) { if (all.Count > 0 && Time.timeScale == 0f) all.Clear(); return; }
            if (Time.unscaledTime >= lookAt) { lookAt = Time.unscaledTime + 1f; Choose(); }
            Camera now = view?.Invoke();
            if (now == null) { all.Clear(); return; }
            Transform eye = now.transform;
            bool cut = (eye.position - eyeAt).sqrMagnitude > 1f || Vector3.Angle(eye.forward, eyeTo) > 30f;   // another shot: what jumped meanwhile nobody saw
            eyeAt = eye.position; eyeTo = eye.forward;
            if (cut) { foreach (Followed f in all.Values) f.track = new OwlTrack(); return; }
            foreach (Followed f in all.Values)
            {
                if (f.who == null || !f.who.isActiveAndEnabled || f.skin == null || !f.skin.isVisible) continue;
                for (int i = 0; i < f.bones.Length; i++) f.pose[i] = f.bones[i] != null ? f.bones[i].localRotation : Quaternion.identity;
                if (f.track.Add(Time.deltaTime, f.root.position, f.root.forward, f.pose, f.walker) is (string kind, int ago, float much)) Tell(f, kind, ago, much);
            }
        }

        /// <summary>The nearest bodies in view. One that comes into view starts with an empty memory.</summary>
        private void Choose()
        {
            Camera eye = view?.Invoke();
            if (eye == null) { all.Clear(); return; }
            Vector3 from = eye.transform.position;
            var near = FindObjectsByType<Animator>(FindObjectsInactive.Exclude, FindObjectsSortMode.None).Where(a => a.isActiveAndEnabled && a.runtimeAnimatorController != null)
                .Select(a => (a, skin: a.GetComponentInChildren<SkinnedMeshRenderer>())).Where(x => x.skin != null && x.skin.isVisible && (x.skin.bounds.center - from).sqrMagnitude < Far * Far)
                .OrderBy(x => (x.skin.bounds.center - from).sqrMagnitude).Take(Most).ToArray();
            foreach (Animator gone in all.Keys.Where(k => near.All(x => x.a != k)).ToArray()) all.Remove(gone);
            foreach (var (a, skin) in near)
            {
                if (all.ContainsKey(a)) continue;
                Transform[] bones = a.isHuman ? Main.Select(a.GetBoneTransform).Where(b => b != null).ToArray() : skin.bones.Where(b => b != null).Take(24).ToArray();
                if (bones.Length < 4) continue;
                Transform root = (a.GetComponentInParent<CharacterController>() as Component ?? a.GetComponentInParent(Type.GetType("UnityEngine.AI.NavMeshAgent, UnityEngine.AIModule") ?? typeof(CharacterController)))?.transform;
                all[a] = new Followed { who = a, root = root != null ? root : a.transform, walker = root != null, skin = skin, bones = bones, pose = new Quaternion[bones.Length] };
            }
        }

        private void Tell(Followed f, string kind, int ago, float much)
        {
            told++;
            Camera eye = view?.Invoke();
            report?.Invoke("motion", new Dictionary<string, object>
            {
                ["kind"] = kind, ["object"] = OwlLayout.Path(f.root), ["frame_id"] = Time.frameCount - ago, ["much"] = much, ["distance"] = eye == null ? 0f : Vector3.Distance(eye.transform.position, f.skin.bounds.center),
                ["rect"] = eye == null ? null : OwlWorld.Rect(f.skin.bounds, eye), ["strip"] = strip?.Invoke("motion", ago),
            });
        }
    }
}
