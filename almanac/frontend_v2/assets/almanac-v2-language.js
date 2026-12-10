(() => {
  const root = document.documentElement;
  let saved;
  try {
    saved = localStorage.getItem('sa-lang');
  } catch {
    // Browser storage can be disabled.
  }
  const preferred = navigator.languages?.[0] || navigator.language || 'en';
  const lang = ['en', 'zh'].includes(saved) ? saved : (/^zh(?:-|$)/i.test(preferred) ? 'zh' : 'en');
  root.dataset.lang = lang;
  root.lang = lang === 'zh' ? 'zh-Hans' : 'en';
  root.classList.add('js');
})();
