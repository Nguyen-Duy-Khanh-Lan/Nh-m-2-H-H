/* Behavior Vision V10.0 — optional, visual state only (no API changes). */
(() => {
  const page = document.body?.dataset.page;
  const observe = (el, opts, cb) => { if (!el) return; const mo = new MutationObserver(cb); mo.observe(el, opts); cb(); };
  if (page === 'analyze') {
    const panel = document.querySelector('.result-panel');
    const exportLink = document.getElementById('video-export');
    if (panel && exportLink) {
      observe(exportLink, {attributes:true,attributeFilter:['class']}, () => {
        panel.classList.toggle('ui-ready', !exportLink.classList.contains('hidden'));
      });
    }
  }
  if (page === 'camera') {
    const panel = document.querySelector('.feed-panel');
    const summary = document.getElementById('live-summary');
    const stageStats = document.querySelector('.stage-panel .mission-stats');
    const state = document.getElementById('live-state');
    if (stageStats && state) {
      observe(state, {subtree:true,characterData:true,childList:true,attributes:true,attributeFilter:['class']}, () => {
        stageStats.classList.toggle('hidden', !['running','paused','completed'].some(x => state.classList.contains(x)));
      });
    }
    if (panel && summary) {
      const initial = summary.textContent.trim();
      observe(summary, {subtree:true,characterData:true,childList:true}, () => {
        panel.classList.toggle('ui-ready', summary.textContent.trim() !== initial);
      });
    }
  }
  const openHashDetails = () => {
    if (!location.hash) return;
    const target = document.getElementById(decodeURIComponent(location.hash.slice(1)));
    if (!target) return;
    const details = target.closest('details.compact-details');
    if (details) details.open = true;
  };
  window.addEventListener('hashchange', openHashDetails);
  openHashDetails();
  // Only enable compact empty-state hiding if our state bindings were initialized.
  if (page === 'camera' || page === 'analyze') document.body.classList.add('ui-compact-ready');
})();
