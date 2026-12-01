// ============================================================
// CHROME DEVTOOLS CONSOLE SCRIPT - Cookie Exporter
// ============================================================
// 1. odoo.com par jao (login hona chahiye)
// 2. F12 dabao (DevTools khulega)
// 3. "Console" tab par click karo
// 4. Neeche diya hua code paste karo aur Enter dabao
// 5. JSON file download ho jayegi
// ============================================================

(function() {
  const targetDomain = 'odoo.com';
  
  // Current page cookies read karo
  const rawCookies = document.cookie.split(';').map(c => c.trim());
  
  // Build Playwright storage_state format
  const cookies = rawCookies.map(c => {
    const eqIdx = c.indexOf('=');
    const name  = eqIdx >= 0 ? c.slice(0, eqIdx).trim() : c;
    const value = eqIdx >= 0 ? c.slice(eqIdx + 1).trim() : '';
    return {
      name,
      value,
      domain:   `.${targetDomain}`,
      path:     '/',
      expires:  -1,
      httpOnly: false,
      secure:   true,
      sameSite: 'Lax'
    };
  }).filter(c => c.name);
  
  const storageState = { cookies, origins: [] };
  const json = JSON.stringify(storageState, null, 2);
  
  // Download as file
  const blob = new Blob([json], { type: 'application/json' });
  const url  = URL.createObjectURL(blob);
  const a    = document.createElement('a');
  a.href     = url;
  a.download = 'odoo_help.json';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
  
  console.log(`✓ Exported ${cookies.length} cookies to odoo_help.json`);
  console.log('  Next: Move the downloaded file to f:\\automation\\sessions\\odoo_help.json');
})();

