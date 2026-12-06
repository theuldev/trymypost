
// Only a few exact YouTube link shapes are ever opened (in a new tab): `watch?v=ID`, `shorts/ID`, `youtu.be/ID` and
// the Studio editor.

const VIDEO_ID = '[A-Za-z0-9_-]{11}'
const WATCH_QUERY = new RegExp(`^\\?v=${VIDEO_ID}$`)
const SHORTS_PATH = new RegExp(`^/shorts/${VIDEO_ID}$`)
const SHORT_LINK_PATH = new RegExp(`^/${VIDEO_ID}$`)
const STUDIO_PATH = new RegExp(`^/video/${VIDEO_ID}/edit$`)

export function validYoutubeVideoUrl(value: string): boolean {
  try {
    const url = new URL(value)
    if (url.protocol !== 'https:' || url.username || url.password || url.port || url.hash) return false
    switch (url.hostname) {
      case 'www.youtube.com':
        return (url.pathname === '/watch' && WATCH_QUERY.test(url.search))
          || (SHORTS_PATH.test(url.pathname) && !url.search)
      case 'youtu.be':
        return SHORT_LINK_PATH.test(url.pathname) && !url.search
      case 'studio.youtube.com':
        return STUDIO_PATH.test(url.pathname) && !url.search
      default:
        return false
    }
  } catch {
    return false
  }
}

/** Opens a video in a new tab. Anything that is not a YouTube video link is refused. */
export async function openYoutubeVideo(url: string): Promise<void> {
  if (!validYoutubeVideoUrl(url)) throw new Error('youtube_url_invalid')
  window.open(url, '_blank', 'noopener,noreferrer')
}
