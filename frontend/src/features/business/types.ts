export type Platform = 'instagram' | 'tiktok' | 'linkedin' | 'youtube_shorts'
export const platformLabels: Record<Platform, string> = {
  instagram: 'Instagram', tiktok: 'TikTok', linkedin: 'LinkedIn', youtube_shorts: 'YouTube Shorts',
}
export interface CompanyProfile {
  name: string; presentation: string; products_services: string; audience: string; tone: string
  differentiators: string; default_cta: string; website: string; primary_color: string; secondary_color: string; logo: string | null
}
export interface Analysis {
  summary: string; speech: string; key_messages: string[]; visual_demonstrations: string[]; on_screen_text: string[]
  thumbnail_moments: number[]; needs_more_context: boolean; missing_information: string
}
export interface Copy { title: string; description: string }
export interface Thumbnail {
  mode: 'frame' | 'ai'; frame_index: number; title: string; text_x: number; text_y: number
  logo_x: number; logo_y: number; crop_x: number; crop_y: number; zoom: number
  primary_color?: string | null; secondary_color?: string | null; logo?: string | null; show_logo?: boolean
}
export const defaultThumbnail: Thumbnail = {
  mode: 'frame', frame_index: 0, title: '', text_x: 0.08, text_y: 0.68, logo_x: 0.08, logo_y: 0.08, crop_x: 0.5, crop_y: 0.5, zoom: 1,
}
export interface VideoKit {
  id: string; platforms: Platform[]; company_name: string; company_snapshot: CompanyProfile
  briefing: { objective: string; cta: string; complement: string }; analysis: Analysis | null; analysis_reviewed: boolean
  copies: Partial<Record<Platform, Copy>>; thumbnail: Partial<Thumbnail>; summary: string
  has_thumbnail: boolean; created_at: string; updated_at: string
  video: { filename: string; duration: number; width: number; height: number; has_audio: boolean }
  task: { id: string; type: string; status: string; progress: number; current_step: string; error?: string } | null
  usage: { stage: string; model: string; total_tokens?: number; cost_usd?: number; estimated_cost_usd?: number }[]
}
