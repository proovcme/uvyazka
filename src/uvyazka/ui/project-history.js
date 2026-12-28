(() => {
  function install() {
    const navigationBar = document.querySelector('.project-bar-nav');
    if (!navigationBar || document.body.classList.contains('public-demo')) return;
    navigationBar.insertAdjacentHTML('afterbegin', `<div class="project-history" aria-label="История переходов">
      <button type="button" data-history-step="back" aria-label="Назад" title="Назад">←</button>
      <button type="button" data-history-step="forward" aria-label="Вперёд" title="Вперёд">→</button></div>`);
    const form = document.createElement('form');
    form.className = 'project-lookup';
    form.role = 'search';
    form.innerHTML = '<input type="search" aria-label="Поиск по проекту" placeholder="Поиск по проекту" maxlength="500" required><button aria-label="Найти" title="Найти"><svg width="17" height="17" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="8" cy="8" r="5.5"/><path d="M12 12l6 6"/></svg></button>';
    const input = form.querySelector('input');
    const params = new URLSearchParams(location.search);
    if (location.hash === '#search') input.value = params.get('search_query') || '';
    form.onsubmit = event => {
      event.preventDefault();
      const project = document.querySelector('#project-select, #projects, .measurement-bar #project')?.value || new URLSearchParams(location.search).get('project');
      if (!input.value.trim() || !project) return;
      const href = '/?' + new URLSearchParams({project, search_query:input.value.trim()}) + '#search';
      if (document.body.classList.contains('project-dashboard')) location.assign(href);
      else window.open(href, '_blank', 'noopener');
    };
    navigationBar.before(form);
    document.addEventListener('keydown', event => {
      if ((event.ctrlKey || event.metaKey) && !event.shiftKey && !event.altKey && event.code==='KeyK' && !document.querySelector('dialog[open]')) {
        event.preventDefault(); input.focus(); input.select();
      }
    });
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
