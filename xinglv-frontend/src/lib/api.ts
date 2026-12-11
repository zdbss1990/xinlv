let csrfToken = ''

export function setApiSession(token: string) {
  csrfToken = token
}

export function mutationHeaders(token = csrfToken) {
  return { 'X-Xinglv-Request': '1', ...(token ? { 'X-CSRF-Token': token } : {}) }
}

export function invalidateApiSession(status: number, token: string | undefined) {
  if (status === 401 && token && token === csrfToken) window.dispatchEvent(new Event('xinglv-auth-expired'))
}

export async function apiFetch(input: RequestInfo | URL, options: RequestInit = {}) {
  const token = csrfToken
  const headers = new Headers(options.headers)
  if (options.method && !['GET', 'HEAD', 'OPTIONS'].includes(options.method.toUpperCase())) {
    for (const [name, value] of Object.entries(mutationHeaders(token))) headers.set(name, value)
  }
  const response = await fetch(input, { ...options, headers })
  invalidateApiSession(response.status, token)
  return response
}
