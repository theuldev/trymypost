import type { TranslationDict } from '@/i18n'

// Spoken description of the character counters next to the channel fields.
export const organizerLimitsDict: TranslationDict = {
  'pt-BR': {
    'organizer.limit.summary': '{used} de {max} {unit}.',
    'organizer.limit.unit.utf16': 'caracteres',
    'organizer.limit.unit.chars': 'caracteres',
    'organizer.limit.unit.bytes': 'bytes',
    'organizer.limit.unit.tags': 'hashtags',
    'organizer.limit.near': 'Perto do limite.',
    'organizer.limit.over': 'Acima do limite.',
    'organizer.limit.soft': 'É só um aviso: você pode salvar assim.',
    'organizer.limit.withTags': 'Inclui as hashtags.',
    'organizer.limit.unverified': 'Limite não confirmado, pode mudar.',
  },
  'en-US': {
    'organizer.limit.summary': '{used} of {max} {unit}.',
    'organizer.limit.unit.utf16': 'characters',
    'organizer.limit.unit.chars': 'characters',
    'organizer.limit.unit.bytes': 'bytes',
    'organizer.limit.unit.tags': 'hashtags',
    'organizer.limit.near': 'Close to the limit.',
    'organizer.limit.over': 'Over the limit.',
    'organizer.limit.soft': 'This is only a heads-up: you can still save.',
    'organizer.limit.withTags': 'Includes the hashtags.',
    'organizer.limit.unverified': 'Limit not confirmed, it may change.',
  },
}
