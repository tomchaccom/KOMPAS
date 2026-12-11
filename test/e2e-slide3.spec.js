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
  const rows = page.locator('#impact-cases tr');
  await expect(rows).toHaveCount(7);
  await expect(page.locator('#impact-table thead th')).toHaveText(['수업 과정', '기존 시간', '강사 A', '강사 B', '강사 C']);
  await expect(rows.nth(0).locator('td')).toHaveText(['문제 생성·검수', '2분', '1분 11초', '1분 17초', '1분']);
  await expect(rows.nth(2).locator('td')).toHaveText(['중간 진행 확인', '3분', '1분 31초', '1분 49초', '2분 2초']);
  await expect(rows.nth(3).locator('td')).toHaveText(['부족한 개념 재설명', '5분', '5분 20초', '5분', '5분 13초']);
  await expect(rows.nth(5).locator('td')).toHaveText(['전체 시간', '15분', '13분 2초', '13분 6초', '13분 15초']);
  await expect(rows.nth(6).locator('td')).toHaveText(['절약 시간', '—', '1분 58초', '1분 54초', '1분 45초']);
  await expect(page.locator('#impact-note')).toContainText('강사 3명 실측 · 사용자 제공');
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
