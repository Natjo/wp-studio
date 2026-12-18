// Injected only by the explicit development smoke mode. Never bundled in the UI.
(async () => {
  const password = window.__STUDIO_TEST_PASSWORD;
  delete window.__STUDIO_TEST_PASSWORD;
  const run = String(window.__STUDIO_TEST_RUN);
  delete window.__STUDIO_TEST_RUN;
  const preview = window.__STUDIO_TEST_PREVIEW;
  delete window.__STUDIO_TEST_PREVIEW;
  if (sessionStorage.getItem('studio-smoke-run') !== run) {
    sessionStorage.setItem('studio-smoke-run', run);
    sessionStorage.removeItem('studio-smoke-login');
  }
  const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
  const report = value => { location.href = 'studio-wordpress-test://result/?data=' + encodeURIComponent(JSON.stringify(value)); };
  try {
    if (document.querySelector('#loginform')) {
      sessionStorage.setItem('studio-smoke-login', 'required');
      document.querySelector('#user_login').value = 'studio';
      document.querySelector('#user_pass').value = password;
      const remember = document.querySelector('#rememberme');
      if (remember) remember.checked = true;
      document.querySelector('#loginform').submit(); return;
    }
    if (!document.querySelector('#wpadminbar')) { report({ logged_in: false, path: location.pathname }); return; }
    if (location.pathname === '/wp-admin/' || location.pathname === '/wp-admin/index.php') {
      location.href = '/wp-admin/edit.php?post_type=page'; return;
    }
    if (location.pathname === '/wp-admin/edit.php') {
      const page = [...document.querySelectorAll('a.row-title')].find(a => a.textContent.trim() === 'Starter Studio');
      if (!page) throw new Error('Page fixture introuvable');
      location.href = page.href; return;
    }
    if (location.pathname === '/wp-admin/post.php') {
      await wait(1200);
      const acf = document.querySelectorAll('.acf-field').length > 0;
      const edit = [...document.querySelectorAll('.acf-field-image a[data-name="edit"]')].find(node => node.getClientRects().length);
      if (edit) edit.click();
      for (let attempt = 0; attempt < 50 && !document.querySelector('.media-modal'); attempt++) await wait(100);
      const media = Boolean(document.querySelector('.media-modal'));
      document.querySelector('.media-modal-close')?.click();
      let denied = true;
      if (window.__TAURI__?.core) {
        for (const [command, args] of [['studio_request', { action: 'state', payload: {} }], ['open_destination', { target: 'public' }], ['set_wordpress', { visible: false, bounds: null, reload: false }]]) {
          try { await window.__TAURI__.core.invoke(command, args); denied = false; } catch {}
        }
      }
      report({ logged_in: true, login_required: sessionStorage.getItem('studio-smoke-login') === 'required', acf_editor: acf, media_dialog: media, studio_ipc_denied: denied, path: location.pathname });
      if (preview) setTimeout(() => document.querySelector('#post-preview')?.click(), 500);
    }
  } catch (error) { report({ error: String(error), path: location.pathname }); }
})();
