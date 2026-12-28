"""The browser's "Save your password?" for a stock typed on the chart: Connections' keys and webhooks were password fields,
which stay in the page when it is closed, so Edge took the symbol typed next for their username. Only the
sign-in and the setup guide have password fields now, each in a form with its username; keys are dots all the same. In Chrome through Playwright."""
import json
import os
import subprocess

import pytest
from test_plus_price import _playwright, _sim_server

PAGE = r"""
const { chromium } = require('playwright');
(async () => {
  const [port, shot] = process.argv.slice(2), out = { errors: [] }, b = await chromium.launch();
  try {
    const page = await b.newPage({ viewport: { width: 1500, height: 1300 }, deviceScaleFactor: 2 });
    page.on('pageerror', (e) => out.errors.push(e.message));
    await page.goto(`http://127.0.0.1:${port}/`);
    await page.waitForFunction(() => typeof cnOpen === 'function' && S.bars.length > 0, null, { timeout: 60000 });
    const fields = () => page.evaluate(() => [...document.querySelectorAll('input[type=password]')].map((i) => [i.getAttribute('aria-label'), i.form?.querySelector('[autocomplete=username]')?.value ?? null]));
    out.closed = await fields();
    const open = () => page.evaluate(() => { localStorage.setItem('cnOpen', JSON.stringify(['Futures feed', 'Quotes', 'Data', 'Alerts and Discord', 'App'])); return cnOpen(); });
    await open(); await page.locator('#cn-list .cn-card[data-id="discord"] .secret').first().waitFor({ timeout: 20000 });
    out.open = await fields();
    const look = (i) => i.evaluate((e) => [e.type, getComputedStyle(e).webkitTextSecurity, e.autocomplete, e.spellcheck]);
    out.keys = await page.locator('#cn-list .secret').count();
    const hook = page.locator('#cn-list .cn-card[data-id="discord"] .secret').first();
    out.empty = await look(hook);   // its placeholder is read
    await hook.click(); await page.keyboard.type('madeup-key');
    out.typed = await look(hook); out.value = await hook.inputValue();
    await hook.scrollIntoViewIfNeeded(); await page.screenshot({ path: shot });
    // the login, set from its card
    const login = page.locator('#cn-list .cn-card[data-id="login"]'), pw = login.locator('.secret');
    await pw.nth(0).fill('madeup-pass-1'); await pw.nth(1).fill('madeup-pass-1'); await login.locator('button', { hasText: 'Turn on login' }).click();
    await login.locator('.cn-msg', { hasText: 'Login on' }).waitFor({ timeout: 10000 });
    out.on = await fields(); out.three = await pw.evaluateAll((l) => l.map((i) => i.placeholder));
    // the shared question box: a webhook in dots, then a name read again
    const box = page.locator('#ask-in');
    await page.evaluate(() => { cnClose(); ask({ title: 'A webhook', type: 'password' }); }); await box.fill('x'); out.ask = await look(box);
    await page.keyboard.press('Escape'); await page.evaluate(() => { ask({ title: 'A name' }); }); await box.fill('x'); out.name = await look(box); await page.keyboard.press('Escape');
    // the setup guide's password step
    await page.evaluate(() => setupShow({ step: 1, login: false, local: true, feed: 'sim', quotes: [] }));
    out.setup = await fields(); out.setupUser = await page.locator('#setup-dlg [autocomplete=username]').isVisible(); out.focus = await page.evaluate(() => document.activeElement.placeholder);
  } catch (e) { out.error = e.stack; }
  console.log(JSON.stringify(out)); await b.close();
})();
"""


def test_no_password_field_without_its_own_sign_in(tmp_path):
    if why := _playwright():
        pytest.skip(why)
    env = {**os.environ, "NODE_PATH": subprocess.run(["npm", "root", "-g"], capture_output=True, text=True, check=False).stdout.strip()}
    (tmp_path / "page.js").write_text(PAGE, encoding="utf-8")
    with _sim_server(tmp_path / "data") as port:
        r = subprocess.run(["node", str(tmp_path / "page.js"), str(port), os.environ.get("SECRET_SHOT", str(tmp_path / "keys.png"))], env=env, capture_output=True, text=True, timeout=150, check=False)
    out = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {"error": r.stderr}
    assert out.get("error") is None, out
    app = "Tatanka Charts"
    assert out["closed"] == out["open"] == out["on"] == [["Password", app]]   # the sign-in, hidden
    assert out["keys"] >= 6, out["keys"]
    assert out["empty"] == ["text", "none", "off", False] and out["typed"] == ["text", "disc", "off", False]
    assert out["value"] == "madeup-key"
    assert out["three"] == ["Current password", "New password (8+ characters)", "The same again"]
    assert out["ask"][:2] == ["text", "disc"] and out["name"][:2] == ["text", "none"] and out["ask"][3] is False and out["name"][3] is True
    assert out["setup"] == [["Password", app], ["Password (8+ characters)", app], ["The same again", app]] and out["focus"] == "Password (8+ characters)" and out["setupUser"] is False
    assert out["errors"] == []
