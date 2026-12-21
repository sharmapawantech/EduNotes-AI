import { clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'

/**
 * Merge Tailwind classes safely — combines clsx + tailwind-merge.
 * Usage: cn('base-class', condition && 'conditional-class', props.className)
 */
export function cn(...inputs) {
  return twMerge(clsx(inputs))
}

/**
 * Format seconds to MM:SS or HH:MM:SS
 */
export function formatTime(seconds) {
  if (!seconds && seconds !== 0) return '00:00' // fix: CLEAN-2 — unified with TimestampChip.formatTime
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = Math.floor(seconds % 60)
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
  return `${m}:${String(s).padStart(2, '0')}`
}

/**
 * Truncate long text with ellipsis
 */
export function truncate(str, length = 60) {
  if (!str) return ''
  return str.length > length ? str.slice(0, length) + '…' : str
}

/**
 * Capitalize first letter
 */
export function capitalize(str) {
  if (!str) return ''
  return str.charAt(0).toUpperCase() + str.slice(1)
}

/**
 * Delay helper for animations
 */
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

/**
 * Get initials from name
 */
export function getInitials(name) {
  if (!name) return '?'
  return name.split(' ').map(n => n[0]).slice(0, 2).join('').toUpperCase()
}
