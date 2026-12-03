import { api } from '@/services/api'
import type { Analysis, CompanyProfile, Copy, Platform, Thumbnail, VideoKit } from './types'

export const filePath = (id: string, file: string) => `/api/v1/video-kits/${id}/files/${file}`
export const businessApi = {
  profile: () => api.get<CompanyProfile | null>('/company-profile'),
  saveProfile: (profile: CompanyProfile) => api.put<CompanyProfile>('/company-profile', profile),
  list: () => api.get<VideoKit[]>('/video-kits'),
  get: (id: string) => api.get<VideoKit>(`/video-kits/${id}`),
  upload: (file: File, platforms: Platform[], objective: string, cta: string) => {
    const data = new FormData()
    data.append('file', file); data.append('platforms', JSON.stringify(platforms))
    data.append('objective', objective); data.append('cta', cta)
    return api.post<VideoKit>('/video-kits', data)
  },
  analyze: (id: string) => api.post(`/video-kits/${id}/analysis`),
  review: (id: string, analysis: Analysis) => api.put<VideoKit>(`/video-kits/${id}/analysis`, analysis),
  briefing: (id: string, briefing: VideoKit['briefing']) => api.put<VideoKit>(`/video-kits/${id}/briefing`, briefing),
  generateCopy: (id: string, platform?: Platform) => api.post(`/video-kits/${id}/copy`, { platform }),
  saveCopy: (id: string, platform: Platform, copy: Copy) => api.put<VideoKit>(`/video-kits/${id}/copy/${platform}`, copy),
  generateThumbnail: (id: string, config: Thumbnail) => api.post(`/video-kits/${id}/thumbnail`, config),
  saveThumbnail: (id: string, config: Thumbnail) => api.put<VideoKit>(`/video-kits/${id}/thumbnail`, config),
  frame: (id: string, seconds: number) => api.post(`/video-kits/${id}/frame`, { seconds }),
  cancel: (id: string) => api.post(`/video-kits/${id}/cancel`),
  retry: (id: string) => api.post(`/video-kits/${id}/retry`),
  remove: (id: string) => api.delete(`/video-kits/${id}`),
  export: (id: string) => api.getBlob(`/video-kits/${id}/export`),
}
