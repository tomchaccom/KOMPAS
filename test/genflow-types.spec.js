const { test, expect } = require('@playwright/test');
const fs = require('fs');
const path = require('path');

test('소재 생성 요청에 대분류와 소분류를 함께 전달한다', async ({ page }) => {
  const root = path.resolve(__dirname, '..');
  const html = fs.readFileSync(path.join(root, 'teacher.html'), 'utf8')
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '')
    .replace(/<link\b[^>]*>/gi, '');
  await page.setContent(html);
  await page.addScriptTag({ path: path.join(root, 'js/core/codemission.js') });
  await page.addScriptTag({ path: path.join(root, 'js/ui/genprogress.js') });
  await page.evaluate(() => {
    window.__requests = [];
    CC.onboard = { spread: () => ({}) };
    CC.genProgress.call = async (url, body) => {
      window.__requests.push(body);
      return { examples: [{ title: '명찰', situation: '명찰에 이름을 적어요.', why: '형식 맞추기' }] };
    };
  });
  await page.addScriptTag({ path: path.join(root, 'js/ui/genflow.js') });
  await page.evaluate(() => {
    CC.genflow.init({ students: () => [], room: () => null });
    const major = document.querySelector('#sg-type-major');
    major.value = 'string';
    major.dispatchEvent(new Event('change'));
    const minor = document.querySelector('#sg-type-minor');
    minor.value = '3';
    minor.dispatchEvent(new Event('change'));
    document.querySelector('#sg-concept').click();
  });
  await expect.poll(() => page.evaluate(() => window.__requests.length)).toBe(1);
  const request = await page.evaluate(() => window.__requests[0]);
  expect(request).toMatchObject({ action: 'examples', concept: 'split', typeDetail: '문자열 · 형식화' });
  await expect(page.locator('.sg-ex')).toContainText('명찰');
});
