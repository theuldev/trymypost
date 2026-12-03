import { describe, expect, it, vi } from 'vitest'
import { openJobListing, validJobListingUrl } from './jobLinks'


describe('job listing links', () => {
  it.each(['javascript:alert(1)', 'https://linkedin.com/in/person', 'https://jobs.lever.co.evil.test/a/123', 'http://acme.gupy.io/jobs/1'])('rejects non-listing URL %s', url => {
    expect(validJobListingUrl(url)).toBe(false)
  })
  it('opens a supported listing in an isolated external window', async () => {
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    await openJobListing('https://jobs.lever.co/acme/123')
    expect(open).toHaveBeenCalledWith('https://jobs.lever.co/acme/123', '_blank', 'noopener,noreferrer')
    open.mockRestore()
  })
  it('does not open an unsupported listing', async () => {
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    await expect(openJobListing('file:///private.txt')).rejects.toThrow('resume_job_url_invalid')
    expect(open).not.toHaveBeenCalled()
    open.mockRestore()
  })
})
