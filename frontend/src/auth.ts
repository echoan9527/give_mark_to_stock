import { ref } from 'vue'
import { fetchAuthMe } from './api'
import type { AuthUser } from './types'

export const currentUser = ref<AuthUser | null>(null)
export const authChecked = ref(false)

let pendingCheck: Promise<AuthUser | null> | null = null

export async function ensureAuthChecked(): Promise<AuthUser | null> {
  if (authChecked.value) return currentUser.value
  if (pendingCheck) return pendingCheck
  pendingCheck = fetchAuthMe()
    .then((res) => {
      currentUser.value = res.authenticated ? res.user : null
      authChecked.value = true
      return currentUser.value
    })
    .catch(() => {
      currentUser.value = null
      authChecked.value = true
      return null
    })
    .finally(() => {
      pendingCheck = null
    })
  return pendingCheck
}

export function setAuthUser(user: AuthUser | null) {
  currentUser.value = user
  authChecked.value = true
}

export function clearAuthUser() {
  currentUser.value = null
  authChecked.value = true
}
