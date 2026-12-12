import { test, expect } from '@playwright/test';

// Runs against the public build served by scripts/manage-servers.sh
// (dist-public on :3200); baseURL in playwright.config.ts (:3000) is the admin
// dev server. Verifies the curated nav only.
test.use({ baseURL: 'http://localhost:3200' });

test('public home lists exactly the three analytics pages', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByText('SOTD Analytics')).toBeVisible();
  const links = page.getByRole('navigation').getByRole('link');
  await expect(links).toHaveCount(5); // Brand link + Home + 3 pages
});

test('deep link to product usage renders the SPA', async ({ page }) => {
  await page.goto('/product-usage');
  await expect(page.locator('main')).toBeVisible();
});
