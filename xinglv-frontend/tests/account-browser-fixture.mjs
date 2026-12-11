// For browser checks against a separately configured test workspace.
export async function signInTestAccount(page) {
  const username = process.env.XINGLV_TEST_USERNAME
  const password = process.env.XINGLV_TEST_PASSWORD
  if (!username || !password) throw new Error('请使用隔离测试环境并设置 XINGLV_TEST_USERNAME 和 XINGLV_TEST_PASSWORD。')
  await page.getByLabel('用户名', { exact: true }).fill(username)
  await page.getByLabel('密码', { exact: true }).fill(password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await page.getByRole('button', { name: '退出登录', exact: true }).waitFor()
}
