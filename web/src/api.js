// Small fetch wrapper. Errors carry the server's message and per-field problems.
export class ApiError extends Error {
  constructor(message, fields = {}, status = 0) {
    super(message)
    this.fields = fields
    this.status = status
  }
}

// Every call sends X-Querystead: 1 (the server refuses writes without it, which stops cross-site forms).
// A 401 means the sign-in is missing or expired: App listens for 'qo-signed-out' and shows the sign-in page.
async function call(method, path, body, prefix = '/api') {
  const headers = { 'X-Querystead': '1' }
  if (body) headers['Content-Type'] = 'application/json'
  const res = await fetch(`${prefix}${path}`, {
    method,
    headers,
    credentials: 'same-origin',
    body: body ? JSON.stringify(body) : undefined,
  })
  if (res.status === 401 && prefix === '/api') window.dispatchEvent(new Event('qo-signed-out'))
  let data = {}
  try {
    data = await res.json()
  } catch {
    // non-JSON error page
  }
  if (!res.ok) throw new ApiError(data.error || `Something went wrong (${res.status}).`, data.fields || {}, res.status)
  return data
}

export const loginUrl = () => `/auth/login?${new URLSearchParams({ next: window.location.hash || '#/' })}`

export const api = {
  me: () => call('GET', '/me'),
  logout: () => call('POST', '/logout', undefined, '/auth'),
  meta: () => call('GET', '/meta'),
  matters: (params) => call('GET', `/matters?${new URLSearchParams(params)}`),
  matter: (number) => call('GET', `/matters/${encodeURIComponent(number)}`),
  createMatter: (data) => call('POST', '/matters', data),
  updateMatter: (number, data) => call('PATCH', `/matters/${encodeURIComponent(number)}`, data),
  add: (number, kind, data) => call('POST', `/matters/${encodeURIComponent(number)}/${kind}`, data),
  update: (number, kind, id, data) => call('PATCH', `/matters/${encodeURIComponent(number)}/${kind}/${id}`, data),
  ask: (question, matter) => call('POST', '/copilot', matter ? { question, matter } : { question }),
  conflicts: (name) => call('GET', `/conflicts?${new URLSearchParams({ name })}`),
}
