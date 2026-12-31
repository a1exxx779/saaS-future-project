// @ts-check
// v5 item 22: the identity provider sends a group, an admin gives it a role, and its members have that role.
const { test, expect } = require('./visitor');
const AxeBuilder = require('@axe-core/playwright').default;

const API = 'http://127.0.0.1:8000';
const SCIM = `${API}/api/v1/scim/v2`;
const NAME = 'Platform engineering and reliability, Europe';

for (const width of [1280, 320]) {
  test(`a group gets a role at ${width} px, after a look at whose role changes`, async ({ page, request }) => {
    const mark = `${width}-${Date.now()}`;
    const person = `ana-${mark}@groups.example`;
    const account = { email: `admin-${mark}@groups.example`, password: 'ZelqoraE2EPassword2026!' };
    await request.post(`${API}/api/v1/auth/register`, { data: { ...account, full_name: 'Group Admin' } });
    const login = await (await request.post(`${API}/api/v1/auth/login`, { data: account })).json();
    const made = await request.post(`${API}/api/v1/org/scim/tokens`, { headers: { Authorization: `Bearer ${login.access_token}` } });
    expect(made.status()).toBe(201);
    const provider = { Authorization: `Bearer ${(await made.json()).token}`, 'Content-Type': 'application/scim+json' };
    const user = await (await request.post(`${SCIM}/Users`, { headers: provider, data: { userName: person, displayName: 'Ana Pop', active: true } })).json();
    const group = await (await request.post(`${SCIM}/Groups`, { headers: provider, data: { displayName: NAME, members: [{ value: user.id }] } })).json();

    await page.setViewportSize({ width, height: 800 });
    await page.addInitScript(({ token, who }) => {
      for (const key of ['hide_splash', 'audio_muted', 'tour_seen']) localStorage.setItem(`zelqora_${key}`, 'true');
      localStorage.setItem('zelqora_token', token);
      localStorage.setItem('zelqora_user', who);
    }, { token: login.access_token, who: JSON.stringify(login.user) });
    await page.goto('/sign-in');

    const role = page.getByRole('combobox', { name: `Role of the group ${NAME}` });
    await role.selectOption('admin');
    await expect(page.getByText(`${person}: Viewer to Admin`)).toBeVisible();
    await expect(page.getByText(/decides who is an admin here/)).toBeVisible();
    const found = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
    expect(found.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(', ')}`)).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);

    await page.getByRole('button', { name: 'Give the role Admin' }).click();
    await expect(page.getByRole('button', { name: 'Give the role Admin' })).toHaveCount(0);
    await expect(role).toHaveValue('admin');
    await expect(role).toBeFocused();

    // Under People, the role shows where it comes from, and can't be chosen by hand.
    await page.goto('/organization');
    const byHand = page.getByRole('combobox', { name: 'Role of Ana Pop' });
    await expect(page.getByText(`from ${NAME}`)).toBeVisible();
    await expect(byHand).toHaveCount(0);

    // They leave the group in the identity provider: the role goes, and is chosen by hand again.
    const left = await request.patch(`${SCIM}/Groups/${group.id}`, {
      headers: provider, data: { Operations: [{ op: 'remove', path: `members[value eq "${user.id}"]` }] },
    });
    expect(left.status()).toBe(204);
    await page.reload();
    await expect(byHand).toHaveValue('viewer');
  });
}
