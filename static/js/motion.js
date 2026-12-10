/* Behavior Vision V9.2 Motion UI — independent of backend and existing app.js. */
(() => {
  'use strict';
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const canAnimate = !reducedMotion.matches;
  const $ = id => document.getElementById(id);

  // Reveal each section once on initial scroll. Feature detection ensures no-JS fallback.
  if (canAnimate && 'IntersectionObserver' in window) {
    const blocks = document.querySelectorAll('.page-heading, .insight-card, .main-content > .panel, .main-content > .camera-grid, .main-content > .video-grid, .main-content > .history-grid, .main-content > .dashboard-grid');
    blocks.forEach((el, i) => {
      el.setAttribute('data-motion-reveal', '');
      el.style.setProperty('--motion-delay', `${Math.min(i, 5) * 55}ms`);
    });
    document.body.classList.add('motion-ready');
    const observer = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (entry.isIntersecting) {
          entry.target.classList.add('motion-visible');
          observer.unobserve(entry.target);
        }
      });
    }, {threshold:0.025, rootMargin:'0px 0px 65px 0px'});
    blocks.forEach(el => observer.observe(el));
  }

  function observeState(el, update) {
    if (!el) return;
    update();
    new MutationObserver(update).observe(el, {attributes:true, attributeFilter:['class','data-provider'], childList:true, characterData:true, subtree:true});
  }

  // Watch actual camera state, never fake a camera frame or analysis outcome.
  const cameraStatus = $('camera-state');
  observeState(cameraStatus, () => {
    const running = cameraStatus.classList.contains('active') && /đang chạy/i.test(cameraStatus.textContent || '');
    $('camera-box')?.classList.toggle('is-streaming', !!running);
  });

  // Indeterminate progress shown only when server reports queued/processing.
  const analysisBadge = $('analysis-state');
  const progress = $('analysis-progress');
  const progressLabel = $('analysis-progress-label');
  const uploadText = $('upload-status');
  function syncProgress() {
    if (!progress || !analysisBadge) return;
    const queued = analysisBadge.classList.contains('queued');
    const processing = analysisBadge.classList.contains('analyzing');
    progress.hidden = !(queued || processing);
    const provider = analysisBadge.dataset.provider;
    const engineName = provider === 'ollama' ? 'Local AI (Ollama)' : provider === 'gemini' ? 'Gemini API' : 'AI';
    if (progressLabel) progressLabel.textContent = queued
      ? `Đã tiếp nhận, ${engineName} đang chờ worker nền`
      : `${engineName} đang phân tích nội dung video`;
  }
  observeState(analysisBadge, syncProgress);
  observeState(uploadText, () => {
    // A failed request or completed task must never look busy.
    if (!progress || !analysisBadge) return;
    const text = (uploadText.textContent || '').toLowerCase();
    if (/lỗi|thất bại|không hợp lệ|api key/.test(text) && !analysisBadge.classList.contains('analyzing')) progress.hidden = true;
  });

  // Dynamic cards: animate each unique recorded event only once, not on every poll.
  if (!canAnimate || !('MutationObserver' in window)) return;
  const seen = new Set();
  function animateNewCards(root) {
    if (!root) return;
    const cards = root.querySelectorAll('.event-card, .history-item, .review-entry');
    cards.forEach(card => {
      const signature = `${root.id}:${card.getAttribute('data-id') || card.getAttribute('data-review-session') || ''}:${card.getAttribute('data-review-index') || card.getAttribute('data-start') || ''}:${(card.textContent || '').trim().slice(0,140)}`;
      if (seen.has(signature)) return;
      seen.add(signature);
      card.classList.add('motion-enter');
      card.addEventListener('animationend', () => card.classList.remove('motion-enter'), {once:true});
    });
    // Bound the cache for long-lived camera sessions.
    if (seen.size > 700) {
      const excess = seen.size - 500;
      let i=0;for(const key of seen){seen.delete(key);if(++i>=excess) break;}
    }
  }
  ['live-events','video-events','history-list','history-events','review-feed'].forEach(id => {
    const root = $(id);
    if (!root) return;
    const observer = new MutationObserver(() => animateNewCards(root));
    observer.observe(root,{childList:true,subtree:false});
    animateNewCards(root);
  });
})();
