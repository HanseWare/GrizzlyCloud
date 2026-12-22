import { cloudKeys, type Profile, type CloudKey, type CloudOptions } from './api'
export const dangerous = ['ota_delivery', 'cloud_reset'] as const
export const editable = [
  'name',
  'speaker',
  'headphones',
  'skip',
  'reverse',
  'led',
  'baby_mode',
  'lightring_brightness',
  'enabled',
  'override_cloud',
  'override_fields',
  'field2',
  'field6',
] as const

export function changedPolicy(profile: Profile, selection: CloudOptions) {
  const { configured, policy, limits } = profile.cloud
  const patch: Partial<CloudOptions> = {}
  if (configured)
    for (const key of cloudKeys) {
      if (limits[key] && policy[key] !== selection[key]) patch[key] = selection[key]
    }
  return patch
}

export function needsConfirmation(profile: Profile, selection: CloudOptions): CloudKey[] {
  const { limits, policy, configured } = profile.cloud
  if (!configured) return []
  return dangerous.filter(
    (key) =>
      limits[key] && selection[key] && (!policy[key] || (!policy.enabled && selection.enabled)),
  )
}

export function validField(value: unknown) {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 0xffffffff
}
