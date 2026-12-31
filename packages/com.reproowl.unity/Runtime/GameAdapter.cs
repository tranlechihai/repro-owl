using System.Collections.Generic;
using UnityEngine;

namespace ReproOwl
{
    /// <summary>Something in the world the player can act on.</summary>
    public sealed class WorldTarget
    {
        public string id, title, action;
        public Vector3 point;
        /// <summary>The game itself says the player is close enough.</summary>
        public bool reachable;
        /// <summary>What the game offers here right now ("" when it offers nothing).</summary>
        public string prompt = "";
        /// <summary>Where to press on screen (pixels, origin bottom left), when that is not simply where the point is.</summary>
        public Vector2? screen;
    }

    /// <summary>
    /// The only part that knows a game. It may READ game state; it must never move the player, call a button's callback or set a
    /// flag. Everything the bot does goes through <see cref="OwlInput"/>.
    /// </summary>
    public abstract class GameAdapter
    {
        /// <summary>Set by the game's adapter from a RuntimeInitializeOnLoadMethod(BeforeSceneLoad). Without one, <see cref="UniversalAdapter"/> is used.</summary>
        public static GameAdapter Current;

        public abstract string Project { get; }
        public virtual IEnumerable<string> Capabilities => new string[0];
        /// <summary>Stable facts only (quest step, open panel, what is held). A change bumps state_rev; keep clocks and positions out.</summary>
        public abstract void Facts(IDictionary<string, object> facts);
        public virtual void Targets(List<WorldTarget> targets) { }
        /// <summary>The target a press at this screen point (pixels, origin bottom left) would reach, or null.</summary>
        public virtual string WorldHit(Vector2 screen) => null;
        public virtual Camera View => Camera.main;
        /// <summary>The feet of the player, or null when there is no body to walk.</summary>
        public virtual Transform Body => null;
        /// <summary>UI that only passes a press on to the world (a look pad).</summary>
        public virtual bool PassesThrough(GameObject ui) => false;
        /// <summary>Degrees the view turns per pixel of right-button drag.</summary>
        public virtual float LookDegreesPerPixel => 0.13f;
        /// <summary>QA only: switches one named, deliberate defect on. False when the name is unknown.</summary>
        public virtual bool EnableFault(string name) => false;
        public virtual void Tick() { }
    }
}
