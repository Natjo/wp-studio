// Contract deliberately consumes rendered HTML, as the real starter does.
const button = document.querySelector('[data-load-next]');
const list = document.getElementById('news-list');
let next = document.querySelector('.pagination .next')?.href;
if (button && list && next) {
    button.hidden = false;
    button.addEventListener('click', async () => {
        button.disabled = true;
        button.textContent = 'Chargement…';
        try {
            const response = await fetch(next);
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const page = new DOMParser().parseFromString(await response.text(), 'text/html');
            const incoming = page.getElementById('news-list');
            if (!incoming) throw new Error('Liste absente');
            list.append(...Array.from(incoming.children, node => document.importNode(node, true)));
            next = page.querySelector('.pagination .next')?.href;
            button.hidden = !next;
            button.textContent = 'Charger la page suivante';
        } catch {
            button.textContent = 'Réessayer le chargement';
        } finally {
            button.disabled = false;
        }
    });
}
