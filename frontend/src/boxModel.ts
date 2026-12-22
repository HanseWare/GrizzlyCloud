export type BoxModel = {
  id: string
  name: string
  img_src: string
  crop: [number, number, number] | null
  source: 'custom' | 'community'
  digest: string | null
}
export type BoxModels = { items: BoxModel[]; assignments: Record<string, string> }
