import { createContext, useContext, useEffect, useState } from 'react'

export const StorageAccount = createContext('public')

export function useLocalState<T>(key: string, initial: T, normalize?: (value: T) => T) {
  const namespace = useContext(StorageAccount)
  key = namespace + '.' + key
  const [storageError, setStorageError] = useState(false)
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = window.localStorage.getItem(`xinglv.v1.${key}`)
      if (!raw) return initial
      const parsed = JSON.parse(raw) as T
      return normalize ? normalize(parsed) : parsed
    } catch {
      return initial
    }
  })
  useEffect(() => {
    try {
      window.localStorage.setItem(`xinglv.v1.${key}`, JSON.stringify(value))
      setStorageError(false)
    } catch {
      setStorageError(true)
    }
  }, [key, value])
  return [value, setValue, storageError] as const
}
