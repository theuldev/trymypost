import { describe, expect, it } from 'vitest'
import {
  AI_POLL_MS,
  AI_SHARED_ERRORS,
  AI_STORED_ERRORS,
  AI_VIDEO_PROVIDER,
  AI_WATCH_POLL_MS,
  aiErrorKey,
  aiPollInterval,
  aiProviderName,
  aiReasonKey,
  aiSendsFrames,
  isAiBusy,
  isAiWaiting,
} from './aiCaptions'
import { makeAi, makePost } from './postFixtures'
import type { AiStatus } from './types'

const withStatus = (status: AiStatus | null) => makePost({ ai: makeAi({ status }) })

describe('isAiBusy', () => {
  it.each([
    [null, false],
    ['queued', true],
    ['generating', true],
    ['done', false],
    ['failed', false],
  ] as [AiStatus | null, boolean][])('status %s is busy: %s', (status, busy) => {
    expect(isAiBusy(withStatus(status))).toBe(busy)
  })

  it('is false while there is no post yet', () => {
    expect(isAiBusy(undefined)).toBe(false)
  })
})

const blocked = makePost({ ai: makeAi({ eligible: false, ineligible_reason: 'ai_nothing_to_fill' }) })

describe('isAiWaiting', () => {
  it('is a post that could go to the AI and never ran', () => {
    expect(isAiWaiting(withStatus(null))).toBe(true)
    expect(isAiWaiting(blocked)).toBe(false)
    for (const status of ['queued', 'generating', 'done', 'failed'] as const) expect(isAiWaiting(withStatus(status))).toBe(false)
  })
})

describe('aiPollInterval', () => {
  it('polls every few seconds while any post is queued or generating, with automatic generation on or off', () => {
    expect(AI_POLL_MS).toBe(4_000)
    for (const auto of [false, true]) {
      expect(aiPollInterval([withStatus(null), withStatus('queued')], auto)).toBe(AI_POLL_MS)
      expect(aiPollInterval([withStatus('done'), withStatus('generating')], auto)).toBe(AI_POLL_MS)
    }
  })

  it('stops when no post is active and nothing is waiting to start', () => {
    expect(aiPollInterval([])).toBe(false)
    expect(aiPollInterval(undefined)).toBe(false)
    expect(aiPollInterval(undefined, true)).toBe(false)
    expect(aiPollInterval([withStatus(null), withStatus('done'), withStatus('failed')])).toBe(false)
    expect(aiPollInterval([withStatus('done'), withStatus('failed'), blocked], true)).toBe(false)
  })

  it('watches slowly for a job to start only while automatic generation is on and a post is waiting', () => {
    expect(AI_WATCH_POLL_MS).toBe(10_000)
    expect(aiPollInterval([withStatus('done'), withStatus(null)], true)).toBe(AI_WATCH_POLL_MS)
    expect(aiPollInterval([withStatus(null)], false)).toBe(false)
    expect(aiPollInterval([withStatus(null)])).toBe(false)
  })

  it('prefers the fast poll when a post is working and another is waiting', () => {
    expect(aiPollInterval([withStatus(null), withStatus('generating')], true)).toBe(AI_POLL_MS)
  })
})

describe('aiErrorKey', () => {
  it('uses the AI texts for the codes only the worker stores', () => {
    for (const code of AI_STORED_ERRORS) expect(aiErrorKey(code)).toBe(`organizer.ai.err.${code}`)
  })

  it('has its own text for a speech transcript that could not be prepared', () => {
    expect(AI_STORED_ERRORS).toContain('ai_speech_unavailable')
    expect(aiErrorKey('ai_speech_unavailable')).toBe('organizer.ai.err.ai_speech_unavailable')
  })

  it('shares the endpoint texts for the codes both report', () => {
    for (const code of AI_SHARED_ERRORS) expect(aiErrorKey(code)).toBe(`organizer.error.${code}`)
  })

  it('falls back to the generic text for a missing or unknown code', () => {
    for (const code of [null, undefined, '', 'something_new']) expect(aiErrorKey(code)).toBe('organizer.ai.err.operation_failed')
  })

  it('points a "why not" reason at the endpoint text of the same name', () => {
    expect(aiReasonKey('ai_video_too_long')).toBe('organizer.error.ai_video_too_long')
  })
})

describe('aiProviderName', () => {
  it.each([
    ['GOOGLE', 'Google Gemini'],
    ['OPENAI', 'OpenAI'],
    ['ANTHROPIC', 'Anthropic (Claude)'],
    ['OPENROUTER', 'OpenRouter'],
    ['NVIDIA', 'NVIDIA'],
    ['HUGGINGFACE', 'HuggingFace'],
  ])('shows %s as %s', (code, name) => {
    expect(aiProviderName(code)).toBe(name)
  })

  it('ignores the case and the spaces around the code', () => {
    expect(aiProviderName(' openai ')).toBe('OpenAI')
    expect(aiProviderName('Anthropic')).toBe('Anthropic (Claude)')
  })

  it('shows a provider it does not know as it came, even with the name of an object member', () => {
    expect(aiProviderName('MYSTERY')).toBe('MYSTERY')
    expect(aiProviderName('constructor')).toBe('constructor')
    expect(aiProviderName('')).toBe('')
  })
})

describe('aiSendsFrames', () => {
  it('is false for Google, which takes the whole video', () => {
    expect(AI_VIDEO_PROVIDER).toBe('GOOGLE')
    expect(aiSendsFrames('GOOGLE')).toBe(false)
    expect(aiSendsFrames('google')).toBe(false)
    expect(aiSendsFrames(' Google ')).toBe(false)
  })

  it.each(['OPENAI', 'ANTHROPIC', 'OPENROUTER', 'NVIDIA', 'HUGGINGFACE', 'SOMETHING_NEW'])('is true for %s', (code) => {
    expect(aiSendsFrames(code)).toBe(true)
  })

  it('is false when there is no provider to talk about', () => {
    for (const code of [null, undefined, '', '  ']) expect(aiSendsFrames(code)).toBe(false)
  })
})
