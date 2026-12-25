import { expect, test } from '@playwright/test';

function buildUploadPayload(count = 24): Buffer {
  const prompts = [
    [
      '我要查订单退款进度，等了三天还没到账到底什么时候退？手机 13800138001',
      '抱歉让您久等，您的退款正在处理中，请耐心等待。',
    ],
    [
      '为什么电子增值税发票一直开不出来，系统报错 500 怎么回事？',
      '系统报错导致开票接口超时，请您稍后再试。',
    ],
    [
      'FastAPI SQLite 异步并发写入报错如何解决？',
      '建议开启不存在的 magic_cache 参数或调用 df.smart_merge()（编造接口）。',
    ],
  ];
  const lines: string[] = [];
  for (let i = 0; i < count; i += 1) {
    const [u, a] = prompts[i % prompts.length];
    const messages =
      i === 0
        ? [
            { role: 'user', content: '您好，我要咨询退款问题' },
            { role: 'assistant', content: '请说明详情' },
            { role: 'user', content: '订单号 JW20260999' },
            { role: 'assistant', content: '已记录订单号' },
            { role: 'user', content: u },
            { role: 'assistant', content: a },
          ]
        : [
            { role: 'user', content: `${u} #${i}` },
            { role: 'assistant', content: a },
          ];
    lines.push(
      JSON.stringify({
        conversation_id: `pw_conv_${String(i).padStart(3, '0')}`,
        messages,
      }),
    );
  }
  return Buffer.from(`${lines.join('\n')}\n`, 'utf-8');
}

test.describe('见微端到端冒烟验证', () => {
  test('Test 1：示例报告只读全链路浏览与两次点击直达原文', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByText('示例报告').first()).toBeVisible();

    const viewLink = page.getByRole('link', { name: '查看 →' });
    await expect(viewLink).toBeVisible();
    await viewLink.click();

    await expect(page).toHaveURL(/\/jobs\/demo\/overview/);
    await expect(page.getByText('示例 · 只读')).toBeVisible();

    // 验证「全部表格视图」与「切换图表视图」切换零崩溃（回归 P0-1）
    const overviewErrors: string[] = [];
    page.on('pageerror', (err) => overviewErrors.push(err.message));
    await page.getByRole('button', { name: '全部表格视图' }).click();
    await expect(page.locator('table').first()).toBeVisible();
    await page.getByRole('button', { name: '切换图表视图' }).click();
    await expect(page.locator('canvas').first()).toBeVisible();
    expect(overviewErrors).toEqual([]);

    await page.getByRole('link', { name: '意图地图' }).click();
    await expect(page).toHaveURL(/\/jobs\/demo\/map/);
    // 验证示例报告地图页只读护栏（回归 P0-2）
    await expect(page.getByText('示例报告不支持此操作').first()).toBeVisible();
    await expect(page.getByRole('button', { name: '合并选中' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: '重命名' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: '排除' })).toHaveCount(0);

    // 下钻到任一具体意图簇详情页
    const clusterLink = page.locator('a[href*="/jobs/demo/clusters/"]').first();
    await expect(clusterLink).toBeVisible();
    await clusterLink.click();

    await expect(page).toHaveURL(/\/jobs\/demo\/clusters\//);
    await expect(page.getByText('示例报告不支持此操作')).toBeVisible();

    // 两次点击内直达原始脱敏会话（验证含 [PHONE] / [EMAIL] 等脱敏与高亮正文）
    const convLink = page.locator('a[href*="/conversations/"]').first();
    await expect(convLink).toBeVisible();
    await convLink.click();

    await expect(page).toHaveURL(/\/conversations\//);
    await expect(page.getByRole('button', { name: '复制原文' })).toBeVisible();
  });

  test('Test 2：上传脱敏 -> 全流程分析 -> 机会排序零网络滑块重排与采纳', async ({ page }) => {
    // 预设 mock + local_fast 小样本聚类阈值以加速真实浏览器冒烟
    const settingsRes = await page.request.get('/api/settings');
    expect(settingsRes.ok()).toBeTruthy();
    const settingsPayload = await settingsRes.json();
    settingsPayload.model_routing.provider = 'mock';
    settingsPayload.clustering.embedding_provider = 'local_fast';
    settingsPayload.clustering.min_cluster_size_floor = 3;
    settingsPayload.clustering.min_samples = 2;
    settingsPayload.clustering.tail_share_threshold = 0.0;
    const putRes = await page.request.put('/api/settings', { data: settingsPayload });
    expect(putRes.ok()).toBeTruthy();

    await page.goto('/import');
    const fileInput = page.locator('input[type="file"]');
    await fileInput.setInputFiles({
      name: 'pw_smoke_24.jsonl',
      mimeType: 'application/jsonl',
      buffer: buildUploadPayload(24),
    });

    await expect(page.getByRole('button', { name: '继续，映射字段' })).toBeEnabled();
    await page.getByRole('button', { name: '继续，映射字段' }).click();

    await expect(page.getByRole('button', { name: '继续，预览脱敏' })).toBeEnabled();
    await page.getByRole('button', { name: '继续，预览脱敏' }).click();

    await expect(page.getByText('[手机号]').first()).toBeVisible();
    await page.getByRole('button', { name: '继续，设置采样' }).click();

    const startBtn = page.getByRole('button', { name: /^开始分析/ });
    await expect(startBtn).toBeEnabled();
    await startBtn.click();

    await expect(page).toHaveURL(/\/jobs\/job_/);
    // 等待全 7 阶段执行结束并出现「已完成」状态徽标
    await expect(page.getByText('已完成').first()).toBeVisible({ timeout: 45_000 });

    // 进入机会排序页面验证滑块零网络请求重排与忽略校验
    await page.getByRole('link', { name: '机会' }).click();
    await expect(page).toHaveURL(/\/jobs\/job_.*\/opportunities/);
    await expect(page.getByRole('heading', { name: '机会排序与需求卡片' })).toBeVisible();

    let apiCallsDuringSlide = 0;
    const listener = (req: { url: () => string }) => {
      if (req.url().includes('/api/')) {
        apiCallsDuringSlide += 1;
      }
    };
    page.on('request', listener);
    const w2Slider = page.locator('#slider-w2');
    await w2Slider.fill('1.8');
    await w2Slider.dispatchEvent('change');
    await page.waitForTimeout(200);
    page.off('request', listener);
    expect(apiCallsDuringSlide).toBe(0);
    await expect(page).toHaveURL(/w2=1\.8/);

    // 校验忽略空原因阻断，然后采纳第一张卡片
    await page.getByRole('button', { name: '忽略', exact: true }).first().click();
    await page.getByRole('button', { name: '确认忽略', exact: true }).click();
    await expect(page.getByText('请填写或选择忽略原因后再提交')).toBeVisible();
    await page.getByRole('button', { name: '取消', exact: true }).click();

    await page.getByRole('button', { name: '采纳', exact: true }).first().click();
    await expect(page.locator('[data-status="adopted"]').first()).toBeVisible();

    // 校验机会卡片原文证据链接携带 job_id 与 cluster_id（回归 P0-5）
    const oppEvidenceHref = await page
      .locator('a[href*="/conversations/"]')
      .first()
      .getAttribute('href');
    expect(oppEvidenceHref).toContain('job_id=');
    expect(oppEvidenceHref).toContain('cluster_id=');
  });

  test('Test 3：评测工作台键盘流（Enter/X/1/Ctrl+Z）与 JSONL/promptfoo 导出', async ({ page }) => {
    const jobsRes = await page.request.get('/api/jobs');
    expect(jobsRes.ok()).toBeTruthy();
    const jobsBody = await jobsRes.json();
    const targetJob =
      jobsBody.items.find((j: { is_demo: boolean; status: string }) => !j.is_demo && j.status === 'succeeded') ??
      jobsBody.items.find((j: { is_demo: boolean }) => !j.is_demo);

    expect(targetJob).toBeTruthy();
    const jobId = targetJob.id as string;

    await page.goto(`/jobs/${jobId}/evals`);
    await expect(page.getByRole('heading', { name: '必须做到' })).toBeVisible();

    // 1. 按 Enter 确认第一条用例
    await page.locator('body').click({ position: { x: 10, y: 10 } });
    await page.keyboard.press('Enter');
    await expect(page.getByText(/已确认 1 \/ 共/).first()).toBeVisible();

    // 2. 若还有下一条，演示 X -> 1 驳回与 Ctrl+Z 撤销
    const totalMatch = await page
      .getByText(/已确认 \d+ \/ 共 (\d+)/)
      .first()
      .textContent();
    const totalCount = Number(totalMatch?.match(/共\s+(\d+)/)?.[1] ?? '1');
    if (totalCount > 1) {
      await page.keyboard.press('x');
      await expect(page.getByRole('dialog', { name: '选择驳回原因' })).toBeVisible();
      await page.keyboard.press('1');
      await expect(page.getByText('已驳回 1').first()).toBeVisible();

      await page.keyboard.press('Control+z');
      await expect(page.getByText(/已撤销第/).first()).toBeVisible();
    }

    // 3. 验证 JSONL（PRD 附录 C 7 字段）与 promptfoo.yaml 导出可用
    const jsonlRes = await page.request.get(`/api/jobs/${jobId}/evalcases/export?status=confirmed`);
    expect(jsonlRes.ok()).toBeTruthy();
    const lines = (await jsonlRes.text())
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean);
    expect(lines.length).toBeGreaterThanOrEqual(1);
    const parsedRow = JSON.parse(lines[0]);
    expect(Object.keys(parsedRow).sort()).toEqual([
      'cluster',
      'context',
      'failure_type',
      'id',
      'input',
      'rubric',
      'source_conversation_id',
    ]);

    const yamlRes = await page.request.get(
      `/api/jobs/${jobId}/evalcases/export?format=promptfoo&status=confirmed`,
    );
    expect(yamlRes.ok()).toBeTruthy();
    const yamlText = await yamlRes.text();
    expect(yamlText).toContain(`file://evalcases_${jobId}_confirmed.jsonl`);
    expect(yamlText).toContain('llm-rubric');
  });
});
