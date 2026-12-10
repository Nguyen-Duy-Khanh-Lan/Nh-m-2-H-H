/* Appearance only. No AI calls, no telemetry changes. */
(() => {
  const btn = document.getElementById('bv-theme-toggle');
  if (!btn) return;
  const key = 'behaviorvision-v10-theme';
  let saved = null;
  try { saved = localStorage.getItem(key); } catch (_) {}
  function apply(theme) {
    document.body.dataset.uiTheme = theme;
    const dark = theme === 'dark';
    btn.setAttribute('aria-label', dark ? 'Chuyển giao diện sáng' : 'Chuyển giao diện tối');
    btn.setAttribute('aria-pressed', String(dark));
    btn.innerHTML = dark ? '☀ <span>Chế độ sáng</span>' : '☾ <span>Chế độ tối</span>';
  }
  apply(saved === 'dark' ? 'dark' : 'bright');
  btn.addEventListener('click', () => {
    const next = document.body.dataset.uiTheme === 'dark' ? 'bright' : 'dark';
    apply(next);
    try { localStorage.setItem(key, next); } catch (_) {}
  });
})();
