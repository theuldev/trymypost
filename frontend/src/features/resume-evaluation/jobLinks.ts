export function validJobListingUrl(value: string): boolean {
  try {
    const url = new URL(value)
    if (url.protocol !== 'https:' || url.username || url.password || (url.port && url.port !== '443')) return false
    const path = url.pathname.replace(/\/$/, '')
    const host = url.hostname
    return ((host === 'linkedin.com' || host === 'www.linkedin.com') && /^\/jobs\/view\/(?:[\w-]+-)?\d+$/.test(path)) ||
      (host.endsWith('.gupy.io') && /^\/jobs\/\d+$/.test(path)) ||
      (['boards.greenhouse.io', 'job-boards.greenhouse.io'].includes(host) && /^\/[^/]+\/jobs\/\d+$/.test(path)) ||
      (['jobs.lever.co', 'jobs.eu.lever.co', 'jobs.ashbyhq.com'].includes(host) && /^\/[^/]+\/[\w-]+$/.test(path)) ||
      (host === 'apply.workable.com' && /^\/[^/]+\/j\/[\w-]+$/.test(path))
  } catch { return false }
}

export async function openJobListing(url: string): Promise<void> {
  if (!validJobListingUrl(url)) throw new Error('resume_job_url_invalid')
  window.open(url, '_blank', 'noopener,noreferrer')
}
