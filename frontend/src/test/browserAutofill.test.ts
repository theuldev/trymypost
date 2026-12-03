import { readFileSync } from 'node:fs'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

const source = readFileSync('../extension/content.js', 'utf8')
const profile = {
  personal: { full_name: 'Ana Souza', email: 'ana@example.test', phone: '+5571999999999', city: 'Salvador', country: 'Brasil' },
  professional: { desired_position: 'Analista', salary_expectation: { min: 5000, max: 7000, currency: 'BRL' } },
  links: { linkedin: 'https://linkedin.com/in/ana' },
}
type Candidate = { id: string; field: string; value: string; label: string }
type Response = { candidates: Candidate[]; questions?: Array<{ id: string; label: string; type: string; options?: string[] }>; filled: string[]; skipped: string[]; error: string | null }
let listener: (message: unknown, sender: unknown, respond: (value: Response) => void) => boolean
const message = (data: object): Promise<Response> => new Promise(resolve => listener(data, {}, resolve))
const scan = () => message({ type: 'TRYMYPOST_SCAN_FIELDS_V2', profile })
const fill = (candidates: Array<Pick<Candidate, 'id'>>, answers: Record<string, string> = {}) => message({ type: 'TRYMYPOST_FILL_SELECTED_V2', fieldIds: candidates.map(c => c.id), answers })

// Quickin renders a separate label above a deeply nested Vuetify control.
function quickinField(label: string, control: string) {
  return `<div class="mb-4"><div><div class="mb-0"><label class="text-label-large">${label}</label></div>
    <div class="v-input"><div class="v-input__control"><div class="v-field"><div class="v-field__field">${control}</div></div></div></div>
    </div></div>`
}

beforeEach(() => {
  document.body.innerHTML = ''
  Reflect.deleteProperty(window, '__tryMyPostAutofillInstalled')
  Reflect.deleteProperty(window, '__tryMyPostAutofillListener')
  vi.stubGlobal('chrome', {
    runtime: { onMessage: { removeListener: vi.fn(), addListener: (fn: typeof listener) => { listener = fn } }, sendMessage: vi.fn() },
    storage: { local: { get: async () => ({}) } },
  })
  window.eval(source)
})
afterEach(() => vi.unstubAllGlobals())

it('recognizes Quickin profile fields from their separate labels and fills only selected fields', async () => {
  document.body.innerHTML = quickinField('Nome completo *', '<input id="input-v-0-12" aria-labelledby="input-v-0-12-label">')
    + quickinField('CEP *', '<input id="input-v-0-48" aria-labelledby="input-v-0-48-label">')
    + quickinField('Cidade *', '<input id="input-v-0-39">')
    + quickinField('Linkedin (Link) *', '<textarea id="input-v-0-54"></textarea><textarea readonly aria-hidden="true"></textarea>')
  const result = await message({ type: 'TRYMYPOST_SCAN_FIELDS_V2', profile: { ...profile, personal: { ...profile.personal, postal_code: '40140-110' } } })
  expect(result.candidates.map(c => [c.label, c.value])).toEqual([
    ['Nome completo *', 'Ana Souza'], ['CEP *', '40140-110'], ['Cidade *', 'Salvador'], ['Linkedin (Link) *', 'https://linkedin.com/in/ana'],
  ])
  expect(result.questions).toEqual([])
  await fill(result.candidates.slice(0, 2))
  expect((document.getElementById('input-v-0-12') as HTMLInputElement).value).toBe('Ana Souza')
  expect((document.getElementById('input-v-0-48') as HTMLInputElement).value).toBe('40140-110')
  expect((document.getElementById('input-v-0-39') as HTMLInputElement).value).toBe('')
})

it('labels Quickin manual answers and radio groups without using the first option as the question', async () => {
  document.body.innerHTML = quickinField('Endereço *', '<input id="input-v-0-45" placeholder="Rua, número, complemento...">')
    + quickinField('How would you rate your proficiency in English? *', `<div role="radiogroup">
      <label for="beginner">Beginner</label><input id="beginner" type="radio" name="english" value="Beginner">
      <label for="fluent">Fluent</label><input id="fluent" type="radio" name="english" value="Fluent"></div>`)
  const questions = (await scan()).questions!
  expect(questions.map(q => [q.label, q.options])).toEqual([
    ['Endereço *', []], ['How would you rate your proficiency in English? *', ['Beginner', 'Fluent']],
  ])
  const result = await fill(questions, { [questions[0]!.id]: 'Rua das Flores, 10', [questions[1]!.id]: 'Fluent' })
  expect(result.filled).toEqual(['Endereço *', 'How would you rate your proficiency in English? *'])
  expect((document.getElementById('input-v-0-45') as HTMLInputElement).value).toBe('Rua das Flores, 10')
  expect((document.getElementById('fluent') as HTMLInputElement).checked).toBe(true)
})

it('does not borrow a neighboring field label or override an explicitly associated label', async () => {
  document.body.innerHTML = `<form><div><label>Nome completo</label><input id="unlabelled"><input id="neighbor"></div>
    ${quickinField('Cidade', '<label for="explicit">Empresa atual</label><input id="explicit">')}
    </form>`
  const result = await scan()
  expect(result.candidates).toEqual([])
  expect(result.questions?.map(q => q.label)).toEqual(['unlabelled', 'neighbor', 'Empresa atual'])
})

it.each(['remote', 'hybrid', 'both'])('fills InHire fields from the %s preference', async (workMode) => {
  document.body.innerHTML = `<label for="cep">CEP</label><input id="cep" name="cep">
    <input id="phone" type="tel" placeholder="Celular com DDD" value="+55">
    <label for="salary">Pretensão salarial como PJ</label><input id="salary" placeholder="R$ 0.000,00">
    <div><label>Você tem disponibilidade para trabalhar no modelo híbrido em Florianópolis, com possibilidade de ser remoto?</label>
      <div data-component-name="RadioGroup"><label><input type="radio" name="workModel" value="true">Sim</label><label><input type="radio" name="workModel" value="false">Não</label></div></div>`
  const result = await message({ type: 'TRYMYPOST_SCAN_FIELDS_V2', profile: {
    ...profile, personal: { ...profile.personal, postal_code: '40140-110' },
    professional: { ...profile.professional, work_mode: workMode },
  } })
  expect(result.candidates.map(c => c.value)).toEqual([
    '40140-110', '+5571999999999', '5000,00', workMode === 'remote' ? 'Não' : 'Sim',
  ])
  await fill(result.candidates)
  expect((document.getElementById('phone') as HTMLInputElement).value).toBe('+5571999999999')
  expect((document.querySelector('input[type=radio]:checked') as HTMLInputElement).value).toBe(workMode === 'remote' ? 'false' : 'true')
})

it('keeps an existing complete phone number and leaves unknown work preferences for review', async () => {
  document.body.innerHTML = '<input type="tel" name="phone" value="+5548999999999">'
  expect((await scan()).candidates).toEqual([])
})

it('offers the saved resume and attaches its bytes only when selected', async () => {
  document.body.innerHTML = '<input type="file" name="resume" accept=".pdf,.docx" style="display:none">'
  const fileInput = document.querySelector('input')!
  Object.defineProperty(fileInput, 'files', { value: [], writable: true })
  vi.stubGlobal('DataTransfer', class {
    files: File[] = []
    items = { add: (file: File) => this.files.push(file) }
  })
  const resume = { id: 'resume-id', filename: 'cv.pdf', mime_type: 'application/pdf', size: 9 }
  const result = await message({ type: 'TRYMYPOST_SCAN_FIELDS_V2', profile: { ...profile, resume } })
  expect(result.candidates.map(c => [c.field, c.value])).toEqual([['resume', 'cv.pdf']])
  expect(fileInput.files).toHaveLength(0)
  const change = vi.fn()
  fileInput.addEventListener('change', change)
  const filled = await message({ type: 'TRYMYPOST_FILL_SELECTED_V2', fieldIds: result.candidates.map(c => c.id), resume: { ...resume, data: btoa('%PDF-1.4\n') } })
  expect(filled.filled).toEqual(['resume'])
  expect(fileInput.files?.[0]?.name).toBe('cv.pdf')
  expect(fileInput.files?.[0]?.size).toBe(9)
  expect(change).toHaveBeenCalledOnce()
})

it('identifies Portuguese labels and aria-labelledby without confusing surname or current role', async () => {
  document.body.innerHTML = `
    <label for="first_name">Nome</label><input id="first_name" autocomplete="given-name">
    <label for="b">Sobrenome</label><input id="b">
    <span id="mail-label">E-mail</span><input id="c" aria-labelledby="mail-label">
    <label for="d">Telefone</label><input id="d">
    <label for="e">Localização (Cidade)</label><input id="e">
    <label for="f">Cargo Atual / Último Cargo</label><input id="f">
    <label for="g">Pretensão salarial</label><input id="g">
    <label for="h">LinkedIn</label><input id="h">
    <label for="i">Empresa Atual / Última Empresa</label><input id="i">
    <input name="hotel"><input name="email" aria-hidden="true">`
  const result = await scan()
  expect(result.candidates.map(c => [c.field, c.value])).toEqual([
    ['first name', 'Ana'], ['last name', 'Souza'], ['email', 'ana@example.test'],
    ['phone', '+5571999999999'], ['city', 'Salvador'], ['salary expectation', 'BRL 5000 - 7000'],
    ['linkedin', 'https://linkedin.com/in/ana'],
  ])
  await fill(result.candidates)
  expect((document.getElementById('b') as HTMLInputElement).value).toBe('Souza')
  expect((document.getElementById('f') as HTMLInputElement).value).toBe('')
})

it('lists unmatched text and choice questions without inventing answers', async () => {
  document.body.innerHTML = `<label for="why">Por que quer trabalhar aqui?</label><textarea id="why"></textarea>
    <label for="python">Você já fez projetos com Python?</label><select id="python"><option value="">Selecione</option><option>Sim</option><option>Não</option></select>
    <fieldset><legend>Possui autorização para trabalhar?</legend><label><input type="radio" name="auth" value="yes">Sim</label><label><input type="radio" name="auth" value="no">Não</label></fieldset>`
  const result = await scan()
  expect(result.questions?.map((question) => [question.label, question.type])).toEqual([
    ['Por que quer trabalhar aqui?', 'textarea'],
    ['Você já fez projetos com Python?', 'select'],
    ['Possui autorização para trabalhar?', 'radio'],
  ])
  expect(result.candidates).toEqual([])
})

it('fills a reviewed open answer and a choice without altering an attestation', async () => {
  document.body.innerHTML = `<label for="why">Por que quer trabalhar aqui?</label><textarea id="why"></textarea>
    <label for="python">Você já fez projetos com Python?</label><select id="python"><option value="">Selecione</option><option>Sim</option><option>Não</option></select>
    <fieldset><legend>Você aceita os termos?</legend><label><input type="checkbox" name="terms">Aceito</label></fieldset>`
  const questions = (await scan()).questions || []
  const selected = questions.filter((question) => question.label !== 'Você aceita os termos?')
  const result = await fill(selected, Object.fromEntries(selected.map((question) => [question.id, question.type === 'select' ? 'Sim' : 'Tenho projetos em Python.'])))
  expect(result.filled).toEqual(['Por que quer trabalhar aqui?', 'Você já fez projetos com Python?'])
  expect((document.getElementById('why') as HTMLTextAreaElement).value).toBe('Tenho projetos em Python.')
  expect((document.getElementById('python') as HTMLSelectElement).value).toBe('Sim')
  expect((document.querySelector('input[name="terms"]') as HTMLInputElement).checked).toBe(false)
})

it('notifies page listeners even when framework properties are unavailable in the extension world', async () => {
  document.body.innerHTML = '<input autocomplete="email">'
  const field = document.querySelector('input')!
  const events: string[] = []
  field.addEventListener('input', () => events.push(`input:${field.value}`))
  field.addEventListener('change', () => events.push(`change:${field.value}`))
  await fill((await scan()).candidates)
  expect(events).toEqual(['input:ana@example.test', 'change:ana@example.test'])
})

function countryControl(selected = '') {
  document.body.innerHTML = `<div class="select-shell"><label for="country">País</label>
    ${selected ? `<div class="select__single-value">${selected}</div>` : ''}
    <input id="country" role="combobox" aria-controls="country-list" aria-expanded="false">
    <input aria-hidden="true" tabindex="-1" required></div>`
  const input = document.getElementById('country') as HTMLInputElement
  input.addEventListener('keyup', event => {
    if (event.code !== 'ArrowDown') return
    input.setAttribute('aria-expanded', 'true')
    setTimeout(() => {
      const list = document.createElement('div')
      list.id = 'country-list'
      list.setAttribute('role', 'listbox')
      list.innerHTML = '<div role="option">Brazil (+55)</div><div role="option">Argentina (+54)</div>'
      list.firstElementChild!.addEventListener('click', () => {
        input.value = ''
        input.setAttribute('aria-expanded', 'false')
        const value = document.createElement('div')
        value.className = 'select__single-value'
        value.textContent = 'Brazil (+55)'
        input.parentElement!.append(value)
        list.remove()
      })
      document.body.append(list)
    }, 10)
  })
  return input
}

it('commits a Greenhouse country option instead of leaving text in its search input', async () => {
  countryControl()
  const result = await scan()
  expect(result.candidates.map(c => c.field)).toEqual(['country'])
  const response = await fill(result.candidates)
  expect(response.filled).toEqual(['País'])
  expect(document.querySelector('.select__single-value')?.textContent).toBe('Brazil (+55)')
  expect((document.getElementById('country') as HTMLInputElement).value).toBe('')
})

it('preserves an existing Greenhouse selection whose search input is empty', async () => {
  countryControl('Argentina (+54)')
  expect((await scan()).candidates).toEqual([])
  expect(document.querySelector('.select__single-value')?.textContent).toBe('Argentina (+54)')
})

it('does not overwrite a selection made after preview', async () => {
  countryControl()
  const result = await scan()
  const value = document.createElement('div')
  value.className = 'select__single-value'
  value.textContent = 'Argentina (+54)'
  document.querySelector('.select-shell')!.append(value)
  expect((await fill(result.candidates)).skipped).toEqual(['País:already_filled'])
})

it('preserves a selection committed while asynchronous options are loading', async () => {
  countryControl()
  const result = await scan()
  const filling = fill(result.candidates)
  const selected = document.createElement('div')
  selected.className = 'select__single-value'
  selected.textContent = 'Argentina (+54)'
  document.querySelector('.select-shell')!.append(selected)
  expect((await filling).skipped).toEqual(['País:already_filled'])
  expect(document.querySelector('.select__single-value')?.textContent).toBe('Argentina (+54)')
})

it('matches autocomplete names without treating username as a personal name', async () => {
  document.body.innerHTML = '<input name="username"><input autocomplete="given-name"><input autocomplete="family-name">'
  expect((await scan()).candidates.map(c => [c.field, c.value])).toEqual([
    ['first name', 'Ana'], ['last name', 'Souza'],
  ])
})

it('does not replace a numeric phone with the salary expectation', async () => {
  document.body.innerHTML = '<label for="phone">Telefone</label><input id="phone" type="number">'
  expect((await scan()).candidates.map(c => c.value)).toEqual(['5571999999999'])
})

it('reports an unmatched salary dropdown without leaving uncommitted search text', async () => {
  document.body.innerHTML = `<div class="select-shell"><label for="salary">Pretensão salarial</label>
    <input id="salary" role="combobox" aria-controls="salary-list" aria-expanded="false">
    <div role="listbox" id="salary-list"><div role="option">Até R$ 4.000</div></div></div>`
  const result = await fill((await scan()).candidates)
  expect(result.filled).toEqual([])
  expect(result.skipped).toEqual(['Pretensão salarial:option_not_found'])
  expect((document.getElementById('salary') as HTMLInputElement).value).toBe('')
}, 4000)

it('chooses the city in the profile country among identically named Greenhouse results', async () => {
  document.body.innerHTML = `<div class="select-shell"><label for="candidate-location">Localização (Cidade)</label>
    <input id="candidate-location" role="combobox" aria-controls="cities" aria-expanded="false"></div>`
  const input = document.querySelector('input')!
  input.addEventListener('input', () => {
    if (input.value !== 'Salvador') return
    input.setAttribute('aria-expanded', 'true')
    const list = document.createElement('div')
    list.id = 'cities'
    list.setAttribute('role', 'listbox')
    list.innerHTML = '<div role="option">Salvador, Bahia, Brazil</div><div role="option">Salvador, Lanao del Norte, Philippines</div>'
    list.firstElementChild!.addEventListener('click', () => {
      input.value = ''
      input.setAttribute('aria-expanded', 'false')
      const selected = document.createElement('div')
      selected.className = 'select__single-value'
      selected.textContent = 'Salvador, Bahia, Brazil'
      input.parentElement!.append(selected)
      list.remove()
    })
    document.body.append(list)
  })
  expect((await fill((await scan()).candidates)).filled).toEqual(['Localização (Cidade)'])
  expect(document.querySelector('.select__single-value')?.textContent).toBe('Salvador, Bahia, Brazil')
})

it('installs the current handler over a legacy boolean installation guard', async () => {
  Object.assign(window, { __tryMyPostAutofillInstalled: true })
  const oldListener = listener
  window.eval(source)
  expect(listener).not.toBe(oldListener)
  document.body.innerHTML = '<input name="cep">'
  const result = await message({ type: 'TRYMYPOST_SCAN_FIELDS_V2', profile: { personal: { postal_code: '12345-678' } } })
  expect(result.candidates.map(c => c.value)).toEqual(['12345-678'])
})

it('replaces a referenced older handler and avoids duplicate current handlers', () => {
  const oldListener = listener
  Object.assign(window, { __tryMyPostAutofillInstalled: 1 })
  window.eval(source)
  expect((globalThis as unknown as { chrome: { runtime: { onMessage: { removeListener: unknown } } } }).chrome.runtime.onMessage.removeListener).toHaveBeenCalledWith(oldListener)
  const currentListener = listener
  window.eval(source)
  expect(listener).toBe(currentListener)
})
