/* 최종 발표: 사용자 피드백·효과의 범위, 슬라이드 이동과 시연 복구. */
const { test, expect } = require('@playwright/test');
const BASE = process.env.CC_BASE || 'http://localhost:8123';
const blank = r => r.fulfill({ contentType: 'text/html', body: '<body></body>' });

test('피드백과 실사용 효과를 구분하고 학습일지는 추가 요청으로 표시한다', async ({ page }) => {
  await page.goto(BASE + '/slide3.html#4');
  await expect(page.locator('.slide.on')).toHaveAttribute('aria-label', '사용 테스트 피드백');
  await expect(page.locator('#feedback article')).toHaveCount(6);
  await expect(page.locator('#feedback')).toContainText('학습일지');
  await page.keyboard.press('ArrowRight');
  await expect(page.locator('#fixes')).toContainText('추가 개발 요청');
  await page.goto(BASE + '/slide3.html#10');
  const cases = page.locator('#impact-cases article');
  await expect(cases).toHaveCount(2);
  await expect(cases.nth(0)).toContainText('3명 기준');
  await expect(cases.nth(0).locator('strong')).toHaveText(['10분', '5분']);
  await expect(cases.nth(0)).toContainText('50% 감소');
  await expect(cases.nth(1)).toContainText('본인 사용');
  await expect(cases.nth(1).locator('strong')).toHaveText(['5분', '3분']);
  await expect(cases.nth(1)).toContainText('40% 감소');
  await expect(page.locator('#impact-note')).toContainText('사용자 보고 사례');
  await page.keyboard.press('ArrowRight');
  await expect(page.locator('.slide.on')).toHaveAttribute('aria-label', '감사합니다');
  await expect(page.locator('#next')).toBeDisabled();
});

for (const width of [400, 1280, 1920]) {
  test(`모든 장의 내용과 시연 컨트롤이 화면 안에 표시된다 ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 1920 ? 1080 : 800 });
    await page.route('**/auth.html', blank);
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    for (let i = 1; i <= 11; i++) {
      await page.goto(BASE + '/slide3.html#' + i);
      await expect(page.locator('#pg')).toHaveText(i + ' / 11');
      const clipped = await page.locator('.slide.on').evaluate(s => {
        const b = s.getBoundingClientRect();
        return [...s.querySelectorAll('h1,h2,h3,p,td,th')].some(e => {
          const r = e.getBoundingClientRect();
          return r.bottom > b.bottom + 1 || r.right > b.right + 1;
        });
      });
      expect(clipped, 'slide ' + i).toBe(false);
    }
    await page.goto(BASE + '/slide3.html#9');
    await expect(page.locator('iframe[name="kompas-teacher"]')).toHaveAttribute('src', 'auth.html');
    await expect(page.locator('iframe[name="kompas-student"]')).toHaveAttribute('src', 'auth.html');
    await page.keyboard.press('b');
    await expect(page.locator('#demo')).toHaveClass(/backup/);
    for (const img of await page.locator('.pane img').all()) {
      await expect.poll(() => img.evaluate(e => e.complete && e.naturalWidth > 0)).toBe(true);
    }
    await page.getByRole('button', { name: '강사 크게', exact: true }).click();
    await expect(page.locator('#panes')).toHaveClass('panes t');
    await page.keyboard.press('ArrowRight');
    await expect(page.locator('#demo-cnt')).toHaveText('2 / 12');
    expect(errors).toEqual([]);
  });
}
