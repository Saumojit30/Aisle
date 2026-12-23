import type { ChatCompleteData, AdminStats, CustomerMemory, Product, Order, BudgetSummary } from "@/types"

export const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8080"

const TOKEN_KEY = "aisle_access_token"

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export function getToken(): string | null {
  if (typeof window === "undefined") return null
  return window.localStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string) {
  window.localStorage.setItem(TOKEN_KEY, token)
}

export function clearToken() {
  window.localStorage.removeItem(TOKEN_KEY)
}

export function authHeaders(): Record<string, string> {
  const token = getToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

export interface LoginResult {
  access_token: string
  user_id: string
  email: string
  role: string
}

export async function login(email: string, password: string): Promise<LoginResult> {
  const body = new URLSearchParams({ username: email, password })
  const res = await fetch(`${API_BASE}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body,
  })
  if (!res.ok) throw new ApiError(res.status, "Login failed — check email and password")
  const data = (await res.json()) as LoginResult
  setToken(data.access_token)
  return data
}

async function fetchJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    cache: "no-store",
    ...init,
    headers: { ...authHeaders(), ...(init.headers || {}) },
  })
  if (!res.ok) {
    throw new ApiError(
      res.status,
      res.status === 401 ? "Please log in to view this page" : `Request failed (${res.status})`
    )
  }
  return res.json()
}

export async function sendChatMessage(
  message: string,
  sessionId?: string
): Promise<ChatCompleteData> {
  const data = await fetchJson<any>("/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    // Identity comes from the JWT; no client-supplied customer id is sent.
    body: JSON.stringify({ message, session_id: sessionId || null }),
  })
  return { reply: data.reply, budget: data.budget, session_id: data.session_id }
}

export function streamChatMessage(message: string, sessionId?: string): EventSource {
  const params = new URLSearchParams({
    message,
    ...(sessionId && { session_id: sessionId }),
  })
  // EventSource cannot send headers, so the JWT rides as a query parameter
  // (validated server-side exactly like the Authorization header).
  const token = getToken()
  if (token) params.set("access_token", token)
  return new EventSource(`${API_BASE}/chat/stream?${params}`)
}

export async function fetchAdminStats(): Promise<AdminStats> {
  return fetchJson<AdminStats>("/admin/stats")
}

export async function fetchBudget(sessionId: string): Promise<BudgetSummary> {
  return fetchJson<BudgetSummary>(`/budget/${sessionId}`)
}

export async function fetchProducts(): Promise<Product[]> {
  return fetchJson<Product[]>("/products")
}

export async function fetchOrders(): Promise<Order[]> {
  const rows = await fetchJson<any[]>("/orders")
  return rows.map((o) => ({
    order_id: o.id,
    customer_id: o.customer_id,
    status: o.status,
    items: (o.items || []).map((i: any) => ({
      name: i.name,
      qty: i.quantity ?? i.qty ?? 1,
      price: i.price,
    })),
    total: o.total,
    tracking: o.tracking_number ?? undefined,
  }))
}

export async function fetchCustomers(): Promise<CustomerMemory[]> {
  const rows = await fetchJson<any[]>("/memory/customers")
  return rows.map((c) => ({ ...c, customer_id: c.user_id ?? c.customer_id }))
}

export async function fetchCustomerDetail(id: string): Promise<CustomerMemory> {
  const c = await fetchJson<any>(`/memory/customers/${id}`)
  return { ...c, customer_id: c.user_id ?? c.customer_id }
}

export interface PendingApproval {
  id: string
  thread_id: string
  session_id: string
  customer_id: string
  action_type: string
  payload: Record<string, unknown>
  status: string
  created_at: string
}

export async function fetchApprovals(): Promise<PendingApproval[]> {
  return fetchJson<PendingApproval[]>("/admin/approvals")
}

export async function respondToApproval(
  id: string,
  action: "approved" | "rejected"
): Promise<void> {
  await fetchJson(`/admin/approvals/${id}/respond`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action }),
  })
}
