// For browser checks against a separately configured test workspace.
export async function signInTestAccount(page) {
  const email = process.env.XINGLV_TEST_EMAIL
  const password = process.env.XINGLV_TEST_PASSWORD
  if (!email || !password) throw new Error('请使用隔离测试环境并设置 XINGLV_TEST_EMAIL 和 XINGLV_TEST_PASSWORD。')
  await page.getByLabel('邮箱', { exact: true }).fill(email)
  await page.getByLabel('密码', { exact: true }).fill(password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await page.getByRole('button', { name: '退出登录', exact: true }).waitFor()
}
