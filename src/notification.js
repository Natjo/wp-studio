// Also injected into the unprivileged WordPress view by the native host.
(() => {
  if (window.studioNotice) return;
  let host, timer, lastId;
  window.studioNotice = (notice, css) => {
    if (notice?.id && notice.id === lastId) return;
    clearTimeout(timer);
    host?.remove();
    host = null;
    lastId = notice?.id;
    if (!notice?.message || notice.expires <= Date.now()) return;
    host = document.createElement('div');
    host.id = 'notice';
    host.setAttribute('popover', 'manual');
    const root = host.attachShadow({mode: 'open'});
    if (css) {
      const style = document.createElement('style'); style.textContent = css; root.append(style);
    } else {
      const link = document.createElement('link'); link.rel = 'stylesheet'; link.href = 'notification.css'; root.append(link);
    }
    const card = document.createElement('section');
    card.className = 'toast' + (notice.error ? ' error' : '');
    card.setAttribute('role', notice.error ? 'alert' : 'status');
    const symbol = document.createElement('span'); symbol.className = 'symbol'; symbol.textContent = notice.error ? '!' : '✓'; symbol.setAttribute('aria-hidden', 'true');
    const message = document.createElement('span'); message.className = 'message'; message.textContent = notice.message;
    const close = document.createElement('button'); close.type = 'button'; close.textContent = '×'; close.setAttribute('aria-label', 'Fermer la notification');
    const dismiss = () => {clearTimeout(timer); host?.remove(); host = null;};
    close.onclick = dismiss;
    card.append(symbol, message, close); root.append(card); document.body.append(host);
    host.showPopover(); // Above dialogs and WordPress UI without moving keyboard focus.
    timer = setTimeout(dismiss, Math.max(0, notice.expires - Date.now()));
  };
})();
