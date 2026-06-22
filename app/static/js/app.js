// Shared helpers for the Crescent HR Commission Calculator UI.

// Highlight the active nav link.
(function () {
  const path = window.location.pathname;
  document.querySelectorAll('.nav-link').forEach((a) => {
    if (a.dataset.route === path) a.classList.add('active');
  });
})();

// Toast notifications.
let _toastTimer = null;
function toast(message, kind = '') {
  const el = document.getElementById('toast');
  if (!el) return;
  el.textContent = message;
  el.className = 'toast show ' + kind;
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => { el.className = 'toast ' + kind; }, 3200);
}

// Currency / percent formatting.
const fmtMoney = (n) =>
  '$' + Number(n || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const fmtPct = (n) => Number(n || 0).toLocaleString(undefined, { maximumFractionDigits: 2 }) + '%';

// Tiny fetch wrapper that surfaces JSON errors as toasts.
async function api(url, options = {}) {
  const res = await fetch(url, options);
  let data = null;
  try { data = await res.json(); } catch (_) { /* non-json (e.g. file) */ }
  if (!res.ok) {
    const msg = (data && data.error) || `Request failed (${res.status})`;
    toast(msg, 'err');
    throw new Error(msg);
  }
  return data;
}

async function apiJSON(url, method, body) {
  return api(url, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') node.className = v;
    else if (k === 'html') node.innerHTML = v;
    else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined) node.setAttribute(k, v);
  }
  for (const c of children) {
    if (c == null) continue;
    node.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
  }
  return node;
}
