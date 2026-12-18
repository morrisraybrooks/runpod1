/**
 * Playwright test for Qwen Coder terminal functionality
 * 
 * This test verifies that:
 * 1. The terminal tab can be switched to
 * 2. The terminal is visible when the tab is clicked
 * 3. The xterm.js terminal element is properly initialized
 * 4. The terminal container has the correct size
 * 
 * To run: npx playwright test tests/test_terminal.spec.js
 * Or: playwright test tests/test_terminal.spec.js
 */

const { test, expect } = require('@playwright/test');

// Use a longer timeout for server startup
const SERVER_URL = process.env.TEST_SERVER_URL || 'http://localhost:8000';

test.describe('Qwen Coder Terminal', () => {

  test('Terminal tab switches correctly', async ({ page }) => {
    await page.goto(SERVER_URL);
    
    // Wait for page to load
    await page.waitForSelector('#app');
    
    // Check that chat tab is active by default
    const chatTab = page.locator('.tabBtn[data-tab="chat"]');
    await expect(chatTab).toHaveClass(/active/);
    
    // Terminal panel should not be active initially
    const terminalPanel = page.locator('#terminal');
    await expect(terminalPanel).not.toHaveClass(/active/);
  });

  test('Terminal becomes visible when tab is clicked', async ({ page }) => {
    await page.goto(SERVER_URL);
    await page.waitForSelector('#app');
    
    // Click terminal tab
    const terminalTab = page.locator('.tabBtn[data-tab="terminal"]');
    await terminalTab.click();
    
    // Wait for terminal panel to be active
    const terminalPanel = page.locator('#terminal');
    await expect(terminalPanel).toBeVisible();
    await expect(terminalPanel).toHaveClass(/active/);
    
    // Check xterm container is visible
    const xtermContainer = page.locator('#xtermContainer');
    await expect(xtermContainer).toBeVisible();
    
    // Check dimensions
    const box = await xtermContainer.boundingBox();
    expect(box.height).toBeGreaterThan(300);
    expect(box.width).toBeGreaterThan(300);
  });

  test('Xterm.js creates canvas element', async ({ page }) => {
    await page.goto(SERVER_URL);
    await page.waitForSelector('#app');
    
    // Click terminal tab
    await page.locator('.tabBtn[data-tab="terminal"]').click();
    
    // Wait for xterm to initialize and create canvas
    // xterm.js creates canvas elements for rendering
    const canvas = page.locator('#xtermContainer canvas');
    await expect(canvas).toHaveCount(1);
  });

  test('Terminal status element exists', async ({ page }) => {
    await page.goto(SERVER_URL);
    await page.waitForSelector('#app');
    
    await page.locator('.tabBtn[data-tab="terminal"]').click();
    
    const status = page.locator('#terminalStatus');
    await expect(status).toBeVisible();
  });

  test('Terminal clear button exists', async ({ page }) => {
    await page.goto(SERVER_URL);
    await page.waitForSelector('#app');
    
    await page.locator('.tabBtn[data-tab="terminal"]').click();
    
    // There should be a clear button in the terminal bar
    const clearBtn = page.locator('#terminalBar button[title="Clear terminal"]');
    await expect(clearBtn).toBeVisible();
  });

  test('Settings tab works', async ({ page }) => {
    await page.goto(SERVER_URL);
    await page.waitForSelector('#app');
    
    const settingsTab = page.locator('.tabBtn[data-tab="settings"]');
    await settingsTab.click();
    
    const settingsPanel = page.locator('#settingsPanel');
    await expect(settingsPanel).toBeVisible();
    await expect(settingsPanel).toHaveClass(/active/);
  });

  test('Tab switching preserves terminal state', async ({ page }) => {
    await page.goto(SERVER_URL);
    await page.waitForSelector('#app');
    
    // Switch to terminal
    await page.locator('.tabBtn[data-tab="terminal"]').click();
    await page.waitForSelector('#terminal.active');
    
    // Switch to settings
    await page.locator('.tabBtn[data-tab="settings"]').click();
    await page.waitForSelector('#settingsPanel.active');
    
    // Switch back to terminal
    await page.locator('.tabBtn[data-tab="terminal"]').click();
    await page.waitForSelector('#terminal.active');
    
    // Terminal should still be there
    const xtermContainer = page.locator('#xtermContainer');
    await expect(xtermContainer).toBeVisible();
  });
});
