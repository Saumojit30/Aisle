"use client"

import { useState } from "react"
import { useRouter } from "next/navigation"
import { motion } from "framer-motion"
import { LogIn } from "lucide-react"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { login, clearToken, getToken } from "@/lib/api"

export default function LoginPage() {
  const router = useRouter()
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [loggedIn, setLoggedIn] = useState<boolean>(
    () => typeof window !== "undefined" && !!getToken()
  )

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const result = await login(email, password)
      setLoggedIn(true)
      router.push(result.role === "admin" ? "/admin" : "/orders")
    } catch {
      setError("Login failed — check the email and password.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      className="h-full overflow-y-auto p-6 flex items-start justify-center"
    >
      <Card className="w-full max-w-sm">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-lg">
            <LogIn className="h-5 w-5" /> Log in
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <form onSubmit={onSubmit} className="space-y-3">
            <Input
              type="email"
              placeholder="Email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
            <Input
              type="password"
              placeholder="Password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
            {error && <p className="text-sm text-destructive">{error}</p>}
            <Button type="submit" className="w-full" disabled={busy}>
              {busy ? "Logging in…" : "Log in"}
            </Button>
          </form>
          {loggedIn && (
            <Button
              variant="outline"
              className="w-full"
              onClick={() => {
                clearToken()
                setLoggedIn(false)
              }}
            >
              Log out
            </Button>
          )}
          <div className="text-xs text-muted-foreground space-y-1">
            <p>Demo accounts (seeded):</p>
            <p>Customer — customer@example.com / password123</p>
            <p>Admin — admin@aisle.com / admin123</p>
            <p>
              Orders and account actions need a login; product browsing and
              general chat work anonymously.
            </p>
          </div>
        </CardContent>
      </Card>
    </motion.div>
  )
}
