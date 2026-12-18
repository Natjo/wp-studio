import './notification.js';
import {publicationWarning} from './publication-state.mjs';
const paths = {
  plus: '<path d="M12 5v14M5 12h14"/>' ,
  grid: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  edit: '<path d="m15 4 5 5M4 20l5-1L21 7a2 2 0 0 0-5-5L4 14z"/><path d="M13 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-8"/>',
  upload: '<path d="M12 16V3m-5 5 5-5 5 5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>',
  history: '<path d="M3 11a9 9 0 1 1 2.6 7M3 4v7h7m2-4v5l3 2"/>',
  external: '<path d="M14 3h7v7m0-7L10 14M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5"/>',
  refresh: '<path d="M20 7a9 9 0 0 0-15-2L3 8m0-5v5h5m-4 9a9 9 0 0 0 15 2l2-3m0 5v-5h-5"/>',
  arrow: '<path d="M4 12h16m-6-6 6 6-6 6"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M8 13h8m-8 4h6"/>',
  layers: '<path d="m12 3 10 5-10 5L2 8zm-10 9 10 5 10-5M2 16l10 5 10-5"/>',
  image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8" cy="8" r="1.5"/><path d="m21 15-5-5L6 21"/>',
  lock: '<rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V6a4 4 0 0 1 8 0v4m-4 5v2"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  loader: '<path d="M12 3a9 9 0 1 1-9 9"/>',
};
function icon(name) { return `<svg viewBox="0 0 24 24" aria-hidden="true">${paths[name] || paths.file}</svg>`; }
document.querySelectorAll('[data-icon]').forEach(node => { node.innerHTML = icon(node.dataset.icon); });
const native = window.__TAURI__?.core;
let session;
let current;
let pending = false;
let lastRefresh = 0;
let announcedJob;
let updatePlan;
let switchingSite = false;
let siteEpoch = 0;
let siteImportPlan = null;
let siteImportVerifying = false;
let siteImportJobId = null;
let announcedInstallation = null;
const $ = id => document.getElementById(id);
const text = (id, value) => { $(id).textContent = value; };
const busy = () => pending || ['queued', 'running'].includes(current?.job?.status) || ['queued','running'].includes(current?.installation_job?.status);
const titles = { wordpress: 'WordPress', history: 'Historique' };
const actionTitles = { refresh: 'Actualisation du statut', prepare: 'Vérification de votre site', publish: 'Publication de votre site', rollback: 'Restauration d’une version', start: 'Démarrage de WordPress', stop: 'Arrêt de la copie locale', install_update: 'Installation de l’évolution', undo_update: 'Retour au code précédent', recover_update: 'Rétablissement de WordPress', migrate_runtime: 'Préparation de WordPress' };
async function api(action, payload = {}) {
  const readOnly = ['state', 'job'].includes(action);
  if (!readOnly && current?.project.id) payload = {...payload, site_id:current.project.id};
  let response;
  if (native) response = await native.invoke('studio_request', { action, payload });
  else {
    if (!session) session = await (await fetch('/api/session')).json();
    const result = await fetch(readOnly ? '/api/' + action : '/api/action', readOnly ? {} : {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Studio-Token': session.token }, body: JSON.stringify({ action, payload }),
    });
    response = await result.json();
  }
  if (!response.ok) throw new Error(response.error || 'Cette action n’est pas disponible.');
  return response.data;
}
let activeNotice = null;
function syncNotice() {
  window.studioNotice(activeNotice);
  if (native) native.invoke('set_notification', {notice: activeNotice}).catch(() => {});
}
function showNotice(message, error = false) {
  activeNotice = message ? {id: crypto.randomUUID(), message: String(message), error,
    expires: Date.now() + (error ? 15000 : 7000)} : null;
  syncNotice();
}
let wordpressQueue = Promise.resolve();
let wordpressKey = '';
let wordpressPending;
function syncWordpress(reload = false) {
  if (!native || !current) return;
  const surface = $('wordpress-surface');
  const editing = location.hash === '#wordpress' && current.local.status === 'running' && !current.technical?.recovery_required && !current.runtime_migration?.recovery_required;
  const blocked = $('runtime-migration-modal').open || $('site-import-modal').open || switchingSite || (busy() && current.job?.action !== 'refresh');
  const rect = surface.getBoundingClientRect();
  const width = Math.min(rect.width, innerWidth - rect.x);
  const height = Math.min(rect.height, innerHeight - rect.y);
  const visible = editing && !blocked && width >= 100 && height >= 100 && rect.y >= 0;
  const bounds = visible ? { x: rect.x, y: rect.y, width, height } : null;
  const value = { visible, bounds, reload, siteId: current.project.id };
  const key = JSON.stringify(value);
  if (!reload && key === wordpressKey) return;
  wordpressKey = key;
  wordpressPending = value;
  wordpressQueue = wordpressQueue.then(async () => {
    if (!wordpressPending) return;
    const request = wordpressPending; wordpressPending = null;
    try { await native.invoke('set_wordpress', request); syncNotice(); }
    catch (error) { wordpressKey = ''; showNotice('WordPress n’a pas pu être ouvert dans l’app. ' + String(error), true); }
  });
}
window.addEventListener('resize', () => syncWordpress());
window.addEventListener('scroll', () => syncWordpress(), { passive: true });
new ResizeObserver(() => syncWordpress()).observe($('wordpress-surface'));
$('wordpress-reload').addEventListener('click', () => syncWordpress(true));
function navigate() {
  const selected = location.hash.slice(1) || 'wordpress';
  const view = Object.hasOwn(titles, selected) && !(current && !current.project.id && selected !== 'wordpress') ? selected : 'wordpress';
  if (location.hash !== '#' + view) window.history.replaceState(null, '', '#' + view);
  document.querySelectorAll('[data-view]').forEach(node => { node.hidden = node.dataset.view !== view; });
  document.querySelectorAll('[data-nav]').forEach(node => {
    node.classList.toggle('active', node.dataset.nav === view);
    node.dataset.nav === view ? node.setAttribute('aria-current', 'page') : node.removeAttribute('aria-current');
  });
  document.body.classList.toggle('wordpress-view', view === 'wordpress');
  syncWordpress();
  text('current-section', titles[view]);
  document.title = titles[view] + ' · WP Static Studio';
}
window.addEventListener('hashchange', navigate); navigate();
function formatDate(value) {
  if (!value) return 'Date indisponible';
  return new Intl.DateTimeFormat('fr-FR', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' }).format(new Date(value));
}
function historyRow(item, index) {
  const row = document.createElement('div'); row.className = 'history-row'; row.dataset.version = item.version;
  const marker = document.createElement('span'); marker.className = 'history-marker'; marker.innerHTML = icon(item.active ? 'check' : 'history');
  const copy = document.createElement('div'); copy.className = 'history-description';
  const title = document.createElement('strong'); title.textContent = 'Publication du ' + formatDate(item.created_at);
  const note = document.createElement('p'); note.textContent = item.verified ? `${item.pages ?? '—'} pages · version vérifiée` : 'Déploiement sans validation finale';
  copy.append(title, note);
  const badge = document.createElement('span'); badge.className = 'status-pill ' + (item.active ? 'good' : ''); badge.textContent = item.active ? 'En ligne' : item.verified ? 'Conservée' : 'Non confirmée';
  row.append(marker, copy, badge);
  if (!item.active && item.verified) {
    const button = document.createElement('button'); button.className = 'button secondary'; button.textContent = 'Restaurer';
    button.dataset.restore = item.version; button.disabled = busy() || current.project.publication_available === false;
    button.setAttribute('aria-label', 'Restaurer la publication du ' + formatDate(item.created_at));
    button.addEventListener('click', () => perform('rollback', { version: item.version })); row.append(button);
  }
  return row;
}
let siteMenuKey = '';
let siteMenuSearch = '';
let siteMenuSearchTime = 0;
function siteMenuItems() { return [...$('site-menu').querySelectorAll('button:not(:disabled)')]; }
function closeSiteMenu(restoreFocus = false) {
  if (!$('site-menu').matches(':popover-open')) return;
  $('site-menu').hidePopover();
  $('site-select').setAttribute('aria-expanded', 'false');
  siteMenuSearch = '';
  if (restoreFocus && !$('site-select').disabled) $('site-select').focus();
}
function openSiteMenu(last = false) {
  const trigger = $('site-select');
  if (trigger.disabled) return;
  const menu = $('site-menu');
  const anchor = trigger.getBoundingClientRect();
  const sidebar = document.querySelector('.sidebar').getBoundingClientRect();
  // Stay inside the sidebar: WordPress is a separate native child webview.
  const embedded = document.body.classList.contains('wordpress-view');
  const width = Math.min(280, embedded ? sidebar.width - 24 : Math.max(204, sidebar.width - 24), innerWidth - 24);
  const right = embedded ? sidebar.right : innerWidth;
  menu.style.width = width + 'px';
  menu.style.left = Math.max(12, Math.min(anchor.left, right - width - 12)) + 'px';
  menu.style.top = (anchor.bottom + 7) + 'px';
  menu.style.maxHeight = Math.max(80, innerHeight - anchor.bottom - 23) + 'px';
  if (!menu.matches(':popover-open')) menu.showPopover();
  trigger.setAttribute('aria-expanded', 'true');
  const items = siteMenuItems();
  (last ? items.at(-1) : items.find(item => item.getAttribute('aria-checked') === 'true') || items[0])?.focus();
}
function renderSitePicker(project) {
  const trigger = $('site-select');
  const sites = current.sites?.length ? current.sites : project.id ? [project] : [];
  const key = JSON.stringify(sites);
  if (siteMenuKey !== key) {
    closeSiteMenu();
    $('site-menu-items').replaceChildren(...sites.map(site => {
      const button = document.createElement('button');
      button.type = 'button'; button.role = 'menuitemradio'; button.tabIndex = -1;
      button.dataset.siteId = site.id; button.title = site.name;
      const label = document.createElement('span'); label.textContent = site.name;
      const check = document.createElement('span'); check.innerHTML = icon('check'); check.className = 'site-menu-check';
      button.append(label, check);
      button.addEventListener('click', () => { closeSiteMenu(true); selectSite(site.id); });
      return button;
    }));
    siteMenuKey = key;
  }
  text('site-select-name', project.id ? project.name : 'Choisir un site');
  trigger.value = project.id || ''; trigger.title = project.name;
  trigger.setAttribute('aria-label', project.id ? 'Changer de site : ' + project.name : 'Choisir ou ajouter un site');
  trigger.disabled = busy(); $('add-site').disabled = busy();
  $('site-menu').querySelector('.site-menu-divider').hidden = !sites.length;
  for (const item of $('site-menu-items').children) item.setAttribute('aria-checked', String(item.dataset.siteId === project.id));
  if (busy()) closeSiteMenu();
}
$('site-select').addEventListener('click', () => {
  if ($('site-menu').matches(':popover-open')) closeSiteMenu(true); else openSiteMenu();
});
$('site-select').addEventListener('keydown', event => {
  if (['ArrowDown', 'ArrowUp'].includes(event.key)) { event.preventDefault(); openSiteMenu(event.key === 'ArrowUp'); }
});
$('site-menu').addEventListener('keydown', event => {
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault();
    if (siteMenuItems().includes(document.activeElement)) document.activeElement.click();
    return;
  }
  if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); closeSiteMenu(true); return; }
  if (event.key === 'Tab') { closeSiteMenu(true); return; }
  const items = siteMenuItems(); const index = items.indexOf(document.activeElement);
  let target;
  if (event.key === 'ArrowDown') target = items[(index + 1) % items.length];
  else if (event.key === 'ArrowUp') target = items[(index - 1 + items.length) % items.length];
  else if (event.key === 'Home') target = items[0];
  else if (event.key === 'End') target = items.at(-1);
  else if (event.key.length === 1 && event.key !== ' ' && !event.ctrlKey && !event.metaKey && !event.altKey) {
    if (Date.now() - siteMenuSearchTime > 650) siteMenuSearch = '';
    siteMenuSearchTime = Date.now(); siteMenuSearch += event.key.toLocaleLowerCase('fr');
    target = items.find(item => item.textContent.trim().toLocaleLowerCase('fr').startsWith(siteMenuSearch));
  } else return;
  event.preventDefault(); target?.focus(); target?.scrollIntoView({block:'nearest'});
});
document.addEventListener('pointerdown', event => {
  if (!$('site-menu').contains(event.target) && !$('site-select').contains(event.target)) closeSiteMenu();
});
window.addEventListener('resize', () => closeSiteMenu());
window.addEventListener('blur', () => closeSiteMenu());
window.addEventListener('hashchange', () => closeSiteMenu());
document.querySelector('.sidebar').addEventListener('scroll', () => closeSiteMenu(), {passive:true});

function render() {
  if (!current) return;
  renderSiteImport();
  const { local, online, project, job } = current;
  const managed = project.mode === 'managed';
  renderSitePicker(project);
  $('add-first-site').disabled = busy();
  $('site-empty-state').hidden = Boolean(project.id);
  document.querySelector('.last-publication').hidden = !project.id;
  document.querySelector('.wordpress-tools').hidden = !project.id;
  document.querySelector('.sidebar-options').hidden = !project.id;
  document.querySelector('.sidebar-publication').hidden = !project.id;
  document.querySelector('[data-nav=history]').hidden = !project.id;
  document.querySelector('.site-update-tools').hidden = !project.id || project.technical_updates_available === false;
  text('project-breadcrumb', project.name);
  const running = local.status === 'running'; const locked = busy();
  const recovery = online.status === 'recovery_required';
  const environments = project.environments || [];
  document.querySelectorAll('[data-environment]').forEach(button => {
    const target = environments.find(item => item.name === button.dataset.environment);
    button.hidden = !target;
    button.setAttribute('aria-pressed', String(project.environment === button.dataset.environment));
    button.disabled = locked;
    button.dataset.siteId = target?.site_id || '';
  });
  document.querySelector('.environment-buttons').hidden = !environments.length;
  $('html-minify').checked = current.cloudflare?.export_options?.minify_html === true;
  $('html-minify').disabled = locked || managed || Boolean(current.technical?.recovery_required);
  $('html-minify-help').textContent = managed ? 'Réglage géré par votre agence.' : 'À la prochaine publication.';
  const technical = current.technical || {};
  const technicalRecovery = Boolean(technical.recovery_required) || Boolean(current.runtime_migration?.recovery_required);
  const migration = current.runtime_migration || {};
  $('migrate-runtime').hidden = !project.id || !migration.available || (migration.engine === 'native' && !migration.recovery_required);
  $('migrate-runtime').disabled = locked || Boolean(technical.recovery_required);
  $('migrate-runtime').textContent = migration.recovery_required ? 'Rétablir WordPress' : 'Utiliser WordPress sans Docker';
  $('choose-site-update').disabled = locked || !running || technicalRecovery;
  $('confirm-site-update').disabled = locked || !running || technicalRecovery;
  $('cancel-site-update').disabled = locked;
  $('site-update-review').hidden = !updatePlan;
  $('undo-site-update').hidden = !technical.can_rollback;
  $('undo-site-update').disabled = locked || !running || technicalRecovery;
  $('recover-site-update').hidden = !technical.recovery_required;
  $('recover-site-update').disabled = locked;
  const warning = publicationWarning(current);
  $('publish-recovery').hidden = !warning;
  text('publish-recovery', warning);
  $('publish-recovery').title = warning ? current.last_publication_job?.error || '' : '';
  const publishedAt = current.last_publication?.published_at;
  const publicationTime = $('last-publication-date');
  const publicationDate = publishedAt ? new Date(publishedAt) : null;
  if (publicationDate && !Number.isNaN(publicationDate.getTime())) {
    publicationTime.dateTime = publishedAt;
    publicationTime.textContent = new Intl.DateTimeFormat('fr-FR', { dateStyle: 'medium', timeStyle: 'short' }).format(publicationDate);
  } else {
    publicationTime.removeAttribute('datetime');
    publicationTime.textContent = 'Aucune publication confirmée';
  }
  $('wordpress-surface').hidden = !native;
  $('wordpress-browser-fallback').hidden = Boolean(native) || !project.id;
  $('wordpress-reload').hidden = !native;
  $('wordpress-reload').disabled = !running || locked || technicalRecovery;
  text('runtime-toggle', running ? 'Arrêter la copie locale' : 'Démarrer la copie locale');
  $('runtime-toggle').dataset.jobAction = running ? 'stop' : 'start';
  document.querySelectorAll('[data-destination]').forEach(link => {
    const target = link.dataset.destination;
    link.href = { admin: project.admin_url, local: project.local_url, public: project.public_url, cloudflare: current.cloudflare?.dashboard_url }[target] || '#';
    link.target = '_blank'; link.rel = 'noopener noreferrer';
    const disabled = ['admin', 'local'].includes(target) && (!running || locked || technicalRecovery);
    link.setAttribute('aria-disabled', String(disabled));
  });
  document.querySelectorAll('[data-job-action]').forEach(button => {
    const needsLocal = ['prepare', 'publish'].includes(button.dataset.jobAction);
    button.disabled = locked || technicalRecovery || (needsLocal && (!running || recovery || project.publication_available === false));
  });
  $('refresh').disabled = locked;
  const inProgress = job && ['queued', 'running'].includes(job.status);
  const publicationActive = inProgress && ['publish', 'migrate_runtime'].includes(job.action);
  const publicationModal = $('publication-modal');
  if (publicationActive) {
    text('publication-modal-title', job.action === 'publish' ? 'Publication de votre site' : 'Préparation de WordPress');
    text('publication-modal-hint', job.action === 'publish' ? 'Gardez Studio ouvert pendant la publication.' : 'Gardez Studio ouvert pendant la préparation de votre copie locale.');
    text('publication-modal-message', job.message);
    $('publication-modal-progress').value = job.progress;
    text('publication-modal-value', job.progress + ' %');
    if (!publicationModal.open) publicationModal.showModal();
  } else if (publicationModal.open) publicationModal.close();
  $('operation').hidden = !inProgress || publicationActive || job?.action === 'install_site';
  if (inProgress) {
    text('operation-title', actionTitles[job.action] || 'Opération en cours'); text('operation-message', job.message);
    $('operation-progress').value = job.progress; text('operation-value', job.progress + ' %');
  } else if (job && announcedJob !== job.id) {
    if (['succeeded', 'failed', 'interrupted'].includes(job.status)) {
      if (job.action !== 'refresh' || job.status !== 'succeeded') showNotice(job.error || job.message, job.status !== 'succeeded');
      announcedJob = job.id;
      if (['install_update', 'undo_update', 'recover_update', 'migrate_runtime'].includes(job.action)) syncWordpress(true);
    }
  }
  const key = current.history.map(item => item.version + ':' + item.active + ':' + item.verified).join('|') + ':' + locked;
  if ($('history-list').dataset.key !== key) {
    $('history-list').dataset.key = key;
    const rows = current.history.map(historyRow);
    if (rows.length) $('history-list').replaceChildren(...rows);
    else { $('history-list').textContent = 'Aucune publication conservée pour le moment.'; }
  }
  text('history-count', current.history.length);
  text('history-summary', `${current.history.filter(item => item.verified).length} versions vérifiées`);
  text('checked-at', current.checked_at ? 'Statut vérifié le ' + formatDate(current.checked_at) : 'Statut à actualiser');
  syncWordpress();
}
actionTitles.set_html_minify = 'Option de minification HTML';
$('html-minify').addEventListener('change', event => perform('set_html_minify', {enabled:event.target.checked}));
function renderSiteImport() {
  const dialog=$('site-import-modal');
  const job=current?.installation_job;
  const installing=job && ['queued','running'].includes(job.status);
  if (installing) {
    $('site-import-error').hidden=true;
    siteImportJobId=job.id;
    if (!dialog.open) dialog.showModal();
  } else if (job && siteImportJobId===job.id && ['succeeded','failed','interrupted'].includes(job.status)) {
    siteImportJobId=null;siteImportPlan=null;announcedInstallation=job.id;
    if (job.status==='succeeded') {dialog.close();location.hash='wordpress';showNotice(job.message);}
    else {$('site-import-error').textContent=job.error || job.message;$('site-import-error').hidden=false;}
  } else if (job && !announcedInstallation && ['failed','interrupted'].includes(job.status)) {
    announcedInstallation=job.id;showNotice(job.error || job.message,true);
  }
  document.querySelector('.import-intro').hidden=Boolean(installing);
  $('site-import-choose').hidden=Boolean(installing);
  $('site-import-choose').disabled=siteImportVerifying;
  $('site-import-cancel').disabled=Boolean(installing) || siteImportVerifying;
  $('site-import-review').hidden=!siteImportPlan || Boolean(installing);
  $('site-import-confirm').hidden=!siteImportPlan || Boolean(installing);
  $('site-import-confirm').disabled=siteImportVerifying || !siteImportPlan?.can_install;
  $('site-import-progress').hidden=!installing && !siteImportVerifying;
  $('site-import-message').textContent=installing ? job.message : 'Vérification du paquet signé…';
  if (installing) $('site-import-bar').value=job.progress;else $('site-import-bar').removeAttribute('value');
  if (siteImportPlan) {
    text('site-import-name',siteImportPlan.name);text('site-import-url',siteImportPlan.public_origin);
    text('site-import-runtime',`WordPress ${siteImportPlan.wordpress} · PHP ${siteImportPlan.php}`);
    text('site-import-note',siteImportPlan.requirement_message || (siteImportPlan.existing_site_id ? 'Ce site est déjà installé. Ses contenus seront conservés.' : 'Une copie WordPress locale sera installée sur cet ordinateur.'));
    text('site-import-confirm',siteImportPlan.existing_site_id ? 'Ouvrir le site' : 'Installer le site');
  }
}
function openSiteImport() {
  if (busy()) return;
  siteImportPlan=null;siteImportJobId=null;$('site-import-error').hidden=true;$('site-import-file').value='';
  $('site-import-modal').showModal();renderSiteImport();render();
}
async function closeSiteImport() {
  if (siteImportVerifying || ['queued','running'].includes(current?.installation_job?.status)) return;
  const token=siteImportPlan?.package_token;siteImportPlan=null;$('site-import-modal').close();
  if (token) {try {await api('discard_site_import',{package_token:token});} catch { /* A running job retains its own package. */ }}
  render();
}
async function chooseSiteImport(file) {
  if (siteImportVerifying || ['queued','running'].includes(current?.installation_job?.status)) return;
  siteImportVerifying=true;pending=true;$('site-import-error').hidden=true;render();
  try {
    if (siteImportPlan) await api('discard_site_import',{package_token:siteImportPlan.package_token});
    siteImportPlan=null;
    let response;
    if (native) response=await native.invoke('choose_site_import');
    else {
      if (!file) return;
      if (!file.name.toLowerCase().endsWith('.wpstudio') || !file.size || file.size>700*1024*1024) throw new Error('Choisissez un paquet .wpstudio de moins de 700 Mo.');
      if (!session) session=await (await fetch('/api/session')).json();
      response=await (await fetch('/api/site-package',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Studio-Token':session.token},body:file})).json();
    }
    if (!response.ok) throw new Error(response.error || 'Ce paquet initial n’est pas approuvé.');
    siteImportPlan=response.data;
  } catch(error) {text('site-import-error',error.message || String(error));$('site-import-error').hidden=false;}
  finally {siteImportVerifying=false;pending=false;renderSiteImport();render();}
}
$('add-site').addEventListener('click', () => { closeSiteMenu(); openSiteImport(); });
$('add-first-site').addEventListener('click',openSiteImport);
$('site-import-choose').addEventListener('click',()=> {if(native)chooseSiteImport();else{$('site-import-file').value='';$('site-import-file').click();}});
$('site-import-file').addEventListener('change',()=>chooseSiteImport($('site-import-file').files[0]));
$('site-import-cancel').addEventListener('click',closeSiteImport);
$('site-import-modal').addEventListener('cancel',event=>{event.preventDefault();closeSiteImport();});
$('site-import-modal').addEventListener('close', () => {
  syncWordpress();
  if (document.activeElement === document.body || $('site-menu').contains(document.activeElement)) $('site-select').focus();
});
$('site-import-confirm').addEventListener('click',async()=> {
  if (!siteImportPlan?.can_install || busy())return;
  pending=true;render();
  try {
    const job=await api('install_site',{package_token:siteImportPlan.package_token});
    current.installation_job=job;siteImportJobId=job.id;
  } catch(error) {text('site-import-error',error.message);$('site-import-error').hidden=false;}
  finally {pending=false;render();}
});
async function load() {
  if (switchingSite) return;
  const epoch = siteEpoch;
  const value = await api('state');
  if (epoch !== siteEpoch || switchingSite) return;
  if (current && current.project.id !== value.project.id) {
    updatePlan = null; wordpressKey = '';
    if (native) await native.invoke('set_wordpress', {visible:false, bounds:null, reload:false, siteId:current.project.id});
  }
  current = value; render();
}
async function selectSite(id) {
  if (!current || busy() || id === current.project.id) { render(); return; }
  pending = true; switchingSite = true; siteEpoch++; updatePlan = null; wordpressKey = ''; showNotice(''); render();
  let selected = false;
  try {
    await wordpressQueue;
    await api('select_site', {id});
    current = await api('state'); announcedJob = undefined; location.hash = 'wordpress'; selected = true;
  } catch (error) { showNotice(error.message, true); }
  finally { pending = false; switchingSite = false; wordpressKey = ''; render(); }
  if (selected) { lastRefresh = Date.now(); perform('refresh'); }
}

document.querySelectorAll('[data-environment]').forEach(button => button.addEventListener('click', () => selectSite(button.dataset.siteId)));
async function perform(action, payload = {}) {
  if (busy()) return;
  pending = true; showNotice(''); render();
  try { const job = await api(action, payload); if (current && (!job.site_id || current.project.id === job.site_id)) current.job = job; return true; }
  catch (error) { showNotice(error.message, true); }
  finally { pending = false; if (current) render(); }
}
async function reviewPackage(file) {
  if (busy()) return;
  pending = true; updatePlan = null; showNotice('Vérification du paquet…'); render();
  try {
    let response;
    if (native) response = await native.invoke('choose_site_update', {siteId:current.project.id});
    else {
      if (!file) return;
      if (!file.name.toLowerCase().endsWith('.wpstudio') || file.size > 700 * 1024 * 1024 || !file.size) throw new Error('Choisissez un paquet .wpstudio de moins de 700 Mo.');
      if (!session) session = await (await fetch('/api/session')).json();
      response = await (await fetch('/api/technical-package', { method: 'POST', headers: {
        'Content-Type': 'application/octet-stream', 'X-Studio-Token': session.token, 'X-Studio-Site':current.project.id,
      }, body: file })).json();
    }
    if (!response.ok) throw new Error(response.error || 'Le paquet n’est pas compatible avec ce site.');
    updatePlan = response.data;
    showNotice('');
    if (updatePlan) {
      text('site-update-version', 'Version ' + updatePlan.version);
      text('site-update-summary', `${updatePlan.changed_files} fichiers modifiés · ${updatePlan.removed_files} supprimés`);
    }
  } catch (error) { showNotice(error.message || String(error), true); }
  finally { pending = false; render(); if (updatePlan) $('confirm-site-update').focus(); }
}
$('publication-modal').addEventListener('cancel', event => event.preventDefault());
$('publication-modal').addEventListener('keydown', event => { if (event.key === 'Escape') event.preventDefault(); });
$('choose-site-update').addEventListener('click', () => {
  if (native) reviewPackage();
  else { $('site-update-file').value = ''; $('site-update-file').click(); }
});
$('site-update-file').addEventListener('change', () => reviewPackage($('site-update-file').files[0]));
$('cancel-site-update').addEventListener('click', () => { updatePlan = null; render(); $('choose-site-update').focus(); });
$('confirm-site-update').addEventListener('click', async () => {
  if (updatePlan && await perform('install_update', { package_token: updatePlan.package_token })) { updatePlan = null; render(); }
});
$('undo-site-update').addEventListener('click', () => {
  if (window.confirm('Rétablir le code précédent du site ? Vos contenus, médias et saisies récentes seront conservés. Le site en ligne restera inchangé.')) perform('undo_update');
});
$('recover-site-update').addEventListener('click', () => perform('recover_update'));
document.querySelectorAll('[data-job-action]').forEach(button => button.addEventListener('click', () => perform(button.dataset.jobAction)));
$('refresh').addEventListener('click', () => { lastRefresh = Date.now(); perform('refresh'); });
document.addEventListener('click', event => {
  const link = event.target.closest('[data-destination]');
  if (!link) return;
  if (link.getAttribute('aria-disabled') === 'true') { event.preventDefault(); return; }
  if (native) {
    event.preventDefault();
    if (link.dataset.destination === 'admin') { location.hash = 'wordpress'; return; }
    native.invoke('open_destination', { target: link.dataset.destination, siteId:current.project.id }).catch(() => showNotice('L’ouverture de cette page a échoué.', true));
  }
});
async function poll() {
  try { await load(); } catch (error) { showNotice('Studio ne parvient pas à joindre votre espace local. ' + error.message, true); }
  setTimeout(poll, busy() ? 1500 : 8000);
}
window.addEventListener('focus', () => {
  if (location.hash !== '#wordpress' && current?.project.id && !busy() && Date.now() - lastRefresh > 30000) { lastRefresh = Date.now(); perform('refresh'); }
});
await load().then(() => { if (current?.project.id && !busy()) { lastRefresh = Date.now(); perform('refresh'); } }).catch(error => showNotice(error.message, true));
if (native && current) {
  window.__TAURI__.event.emit('studio:ready', { project: current.project.name, local: current.local.status, title: document.title, origin: location.origin });
}
setTimeout(poll, 1200);

$('migrate-runtime').addEventListener('click', () => {
  const recovering = current.runtime_migration?.recovery_required;
  text('runtime-migration-title', recovering ? 'Rétablir WordPress' : 'WordPress sans Docker');
  text('runtime-migration-description', recovering ? 'Studio va rétablir la copie précédente à partir de la sauvegarde de migration.' : 'Enregistrez votre page dans WordPress avant de continuer. Studio sauvegarde vos contenus, médias et comptes, puis vérifie le moteur intégré sur une copie de contrôle.');
  $('runtime-migration-modal').showModal(); syncWordpress();
});
$('runtime-migration-cancel').addEventListener('click', () => $('runtime-migration-modal').close());
$('runtime-migration-confirm').addEventListener('click', () => { $('runtime-migration-modal').close(); perform('migrate_runtime'); });
$('runtime-migration-modal').addEventListener('close', () => syncWordpress());
