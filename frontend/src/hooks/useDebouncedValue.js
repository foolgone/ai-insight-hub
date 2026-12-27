import { useEffect, useState } from 'react'

/** 对高频输入（如搜索框）做轻量防抖，避免逐键触发接口请求。 */
export function useDebouncedValue(value, delayMs = 250) {
  const [debounced, setDebounced] = useState(value)

  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs)
    return () => clearTimeout(timer)
  }, [value, delayMs])

  return debounced
}
