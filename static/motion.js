/* Motion for the first useful Steam result paint. Anime.js v4.5.0 is vendored locally. */
(() => {
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let activeAnimation = null;
  let activeTargets = [];
  const feedback = new Map();

  function cancelActive() {
    if (activeAnimation) activeAnimation.cancel();
    if (activeTargets.length && window.anime) window.anime.set(activeTargets, { opacity: 1, y: 0 });
    activeAnimation = null;
    activeTargets = [];
  }

  function revealResults(root) {
    cancelActive();
    const targets = [...root.querySelectorAll(".card, tbody tr")].slice(0, 24);
    if (!targets.length || !window.anime) return;
    if (reducedMotion.matches) {
      window.anime.set(targets, { opacity: 1, y: 0 });
      return;
    }
    activeTargets = targets;
    activeAnimation = window.anime.animate(targets, {
      opacity: { from: 0 },
      y: { from: 8 },
      duration: 240,
      delay: window.anime.stagger(14),
      ease: "out(3)",
      onComplete: () => { activeAnimation = null; activeTargets = []; },
    });
  }

  function cancelFeedback() { for(const animation of feedback.values())animation.revert();feedback.clear(); }
  function animateFeedback(target,kind) {
    if(!target || !window.anime)return;
    feedback.get(target)?.revert();feedback.delete(target);
    if(reducedMotion.matches)return;
    const animation=window.anime.animate(target,kind==='pulse'?{scale:[1,.9,1],duration:180,ease:'out(2)'}:{opacity:[.82,1],y:kind==='panel'?[4,0]:[0,0],duration:160,ease:'out(3)'});
    feedback.set(target,animation);
    animation.then(()=>{if(feedback.get(target)===animation)feedback.delete(target);});
  }
  function handlePreferenceChange() {
    if (reducedMotion.matches) {cancelActive();cancelFeedback();}
  }

  reducedMotion.addEventListener("change", handlePreferenceChange);
  window.GamePromoMotion = { revealResults, updateResults:root=>animateFeedback(root,"results"), revealPanel:root=>animateFeedback(root,"panel"), pulse:button=>animateFeedback(button,"pulse") };
  window.addEventListener("pagehide", event => {
    cancelActive();cancelFeedback();
    if(!event.persisted){reducedMotion.removeEventListener("change", handlePreferenceChange);
    delete window.GamePromoMotion;}
  });
})();
