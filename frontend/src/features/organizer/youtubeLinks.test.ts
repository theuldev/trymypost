import { beforeEach, describe, expect, it, vi } from 'vitest'
import { openYoutubeVideo, validYoutubeVideoUrl } from './youtubeLinks'



const ID = 'dQw4w9WgXcQ'

describe('validYoutubeVideoUrl', () => {
  it.each([
    [`https://www.youtube.com/watch?v=${ID}`],
    [`https://www.youtube.com/shorts/${ID}`],
    [`https://youtu.be/${ID}`],
    [`https://studio.youtube.com/video/${ID}/edit`],
    // The default port is the same address.
    [`https://www.youtube.com:443/watch?v=${ID}`],
  ])('accepts %s', (url) => {
    expect(validYoutubeVideoUrl(url)).toBe(true)
  })

  it.each([
    ['plain http', `http://www.youtube.com/watch?v=${ID}`],
    ['another host', `https://www.example.com/watch?v=${ID}`],
    ['a look-alike host', `https://www.youtube.com.evil.example/watch?v=${ID}`],
    ['a prefix look-alike', `https://evilyoutube.com/watch?v=${ID}`],
    ['the host without www', `https://youtube.com/watch?v=${ID}`],
    ['the mobile host', `https://m.youtube.com/watch?v=${ID}`],
    ['user info that hides the real host', `https://www.youtube.com@evil.example/watch?v=${ID}`],
    ['a user name', `https://user@www.youtube.com/watch?v=${ID}`],
    ['a password', `https://user:secret@www.youtube.com/watch?v=${ID}`],
    ['another port', `https://www.youtube.com:8443/watch?v=${ID}`],
    ['a fragment', `https://www.youtube.com/watch?v=${ID}#t=10`],
    ['extra query parameters', `https://www.youtube.com/watch?v=${ID}&list=PL123`],
    ['a query before the id', `https://www.youtube.com/watch?list=PL123&v=${ID}`],
    ['no id', 'https://www.youtube.com/watch?v='],
    ['a short id', 'https://www.youtube.com/watch?v=abc'],
    ['a long id', `https://www.youtube.com/watch?v=${ID}${ID}`],
    ['an id with path characters', 'https://www.youtube.com/watch?v=../../etc/pas'],
    ['another page of the site', 'https://www.youtube.com/feed/subscriptions'],
    ['the watch page without a query', 'https://www.youtube.com/watch'],
    ['a shorts path with a query', `https://www.youtube.com/shorts/${ID}?feature=share`],
    ['a short link with a path below the id', `https://youtu.be/${ID}/extra`],
    ['a short link with a query', `https://youtu.be/${ID}?t=5`],
    ['a Studio page that is not the editor', `https://studio.youtube.com/video/${ID}/analytics`],
    ['a Studio channel page', 'https://studio.youtube.com/channel/UC123'],
    ['a javascript URL', 'javascript:alert(1)'],
    ['a data URL', 'data:text/html,<script>alert(1)</script>'],
    ['something that is not a URL', 'not a url'],
    ['an empty string', ''],
  ])('refuses %s', (_name, url) => {
    expect(validYoutubeVideoUrl(url)).toBe(false)
  })
})

describe('openYoutubeVideo', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('opens a valid link in a new tab without opener or referrer', async () => {
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    await openYoutubeVideo(`https://www.youtube.com/watch?v=${ID}`)
    await openYoutubeVideo(`https://youtu.be/${ID}`)
    expect(open).toHaveBeenNthCalledWith(1, `https://www.youtube.com/watch?v=${ID}`, '_blank', 'noopener,noreferrer')
    expect(open).toHaveBeenNthCalledWith(2, `https://youtu.be/${ID}`, '_blank', 'noopener,noreferrer')
  })

  it('refuses anything else before it reaches the browser', async () => {
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    await expect(openYoutubeVideo('https://evil.example/watch?v=dQw4w9WgXcQ')).rejects.toThrow('youtube_url_invalid')
    await expect(openYoutubeVideo('http://www.youtube.com/watch?v=dQw4w9WgXcQ')).rejects.toThrow('youtube_url_invalid')
    expect(open).not.toHaveBeenCalled()
  })
})
