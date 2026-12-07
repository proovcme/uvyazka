(() => {
  function install() {
    const navigationBar = document.querySelector('.project-bar-nav');
    if (!navigationBar || document.body.classList.contains('public-demo')) return;
    navigationBar.insertAdjacentHTML('afterbegin', `<div class="project-history" aria-label="История переходов">
      <button type="button" data-history-step="back" aria-label="Назад" title="Назад">←</button>
      <button type="button" data-history-step="forward" aria-label="Вперёд" title="Вперёд">→</button></div>`);
    const update = () => {
      if (!window.navigation) return;
      for (const button of document.querySelectorAll('[data-history-step]')) {
        button.disabled = button.dataset.historyStep==='back' ? !navigation.canGoBack : !navigation.canGoForward;
      }
    };
    document.addEventListener('click', event => {
      const step = event.target.closest?.('[data-history-step]')?.dataset.historyStep;
      if (step!=='back' && step!=='forward') return;
      const request = new CustomEvent('uvyazka-history-step', {cancelable:true,detail:step});
      if (document.dispatchEvent(request)) history[step]();
    });
    document.addEventListener('uvyazka-history-refresh', update);
    window.navigation?.addEventListener('currententrychange', update);
    window.addEventListener('pageshow', update);
    update();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',install,{once:true});
  else queueMicrotask(install);
})();
