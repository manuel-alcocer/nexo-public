const theme = document.querySelector('#theme');
const root = document.documentElement;

function applyTheme(light) {
  root.dataset.theme = light ? 'light' : 'dark';
  document.querySelector('meta[name="theme-color"]').content = light ? '#f0f5fb' : '#080e19';
  theme.title = light ? 'Activar modo oscuro' : 'Activar modo claro';
  theme.setAttribute('aria-label', theme.title);
  theme.querySelector('use').setAttribute('href', light ? '#moon' : '#sun');
}

function setupTheme() {
  let saved;
  try { saved = localStorage.getItem('nexo.theme'); } catch { /* Storage is optional. */ }
  applyTheme(saved === 'light');
  theme.onclick = () => {
    applyTheme(root.dataset.theme !== 'light');
    try { localStorage.setItem('nexo.theme', root.dataset.theme); } catch { /* Keep it for this tab. */ }
  };
}

setupTheme();
